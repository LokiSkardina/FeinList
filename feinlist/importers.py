"""File-specific adapters. Based on the supplied Kinoposk_votes.csv sample."""

import csv
import hashlib
import io
import re

from .storage import ValidationError, clean_fields, now


class KinopoiskCSV:
    required={"backup_id","Title","Original Title","Type","Year","Genres"}
    categories={"Фильм":"movie","Сериал":"series","Мультфильм":"cartoon","Мультсериал":"cartoon"}

    def parse(self,data,max_items):
        try:
            if data.startswith((b"\xff\xfe",b"\xfe\xff")):
                content=data.decode("utf-16");encoding="UTF-16 LE" if data.startswith(b"\xff\xfe") else "UTF-16 BE"
            elif b"\x00" in data[:512]:content=data.decode("utf-16-le");encoding="UTF-16 LE"
            else:content=data.decode("utf-8-sig");encoding="UTF-8"
        except UnicodeError:raise ValidationError("Could not decode the CSV. UTF-16 and UTF-8 are supported.") from None
        delimiter=None
        for candidate in ("\t",",",";"):
            try:headers=next(csv.reader(io.StringIO(content),delimiter=candidate,strict=True),[])
            except csv.Error:continue
            if self.required.issubset(headers):delimiter=candidate;break
        if delimiter is None:raise ValidationError("Unknown CSV format. A Kinopoisk export with backup_id, Title, Original Title, Type, Year and Genres columns is required.")
        reader=csv.DictReader(io.StringIO(content),delimiter=delimiter,strict=True)
        if len(reader.fieldnames)!=len(set(reader.fieldnames)):raise ValidationError("The CSV has duplicate column headers.")
        scope=hashlib.sha256(data).hexdigest();stamp=now();rows=[];ranges=0
        try:
            for index,raw in enumerate(reader):
                if index>=max_items:raise ValidationError("A transfer file supports up to 20,000 works.")
                if None in raw or any(value is None for value in raw.values()):raise ValidationError("A CSV row has an incorrect number of columns.")
                imported_title=raw["Title"].strip()
                title=raw.get("English Title","").strip() or raw["Original Title"].strip() or imported_title
                backup_id=raw["backup_id"].strip()
                if not backup_id or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}",backup_id):raise ValidationError("The CSV contains an invalid backup_id row identifier.")
                genres=[part.strip() for part in raw["Genres"].split(",") if part.strip()]
                category="anime" if "аниме" in {genre.casefold() for genre in genres} else self.categories.get(raw["Type"].strip())
                year=raw["Year"].strip()
                if year and not re.fullmatch(r"[0-9]{4}(?:\s*[-–—]\s*(?:[0-9]{4})?)?",year):raise ValidationError("The CSV contains an invalid year. Check the file before importing.")
                if re.search(r"[-–—]",year):ranges+=1
                fields=clean_fields({"title":title,"original_title":raw["Original Title"].strip(),"release_year":int(year[:4]) if year else None,"genres":genres,"description":"","status":None,"source_provider":"kinopoisk_csv","source_id":f"file:{scope}:row:{backup_id}","source_url":None,"cover_path":None,"cover_mode":"auto"},partial=True)
                fields["category"]=category
                origin=hashlib.sha256(f"kinopoisk_csv\0{scope}\0{backup_id}".encode()).hexdigest()
                # Source metadata is not a manual edit. Its original snapshot
                # is retained by matching before any confirmed enrichment.
                rows.append({"fields":fields,"origin":origin,"created_at":stamp,"updated_at":stamp,"manual_edits":[],"cover_file":None,"cover_asset":None,"include":category is not None,"source_history":[{**fields,"title":imported_title}]})
        except csv.Error:raise ValidationError("The CSV is malformed. Check its quotes, separators and field lengths.") from None
        return rows,{"encoding":encoding,"delimiter":"TAB" if delimiter=="\t" else delimiter,"columns":len(reader.fieldnames),"year_ranges":ranges}
