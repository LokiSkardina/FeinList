import csv
import io
import tempfile
import unittest
from pathlib import Path

from feinlist.api import LibraryAPI
from feinlist.importers import KinopoiskCSV
from feinlist.storage import ValidationError

ROOT=Path(__file__).resolve().parents[1]
HEADERS=["My rating","backup_id","Date","Title","Original Title","Type","Year","Genres","Countries","Runtime","Age limit","MPAA","Budget","Box USA","Box world","Box RU","Audience","Knrm rating","Knrm cnt","IMDb rating","IMDb cnt","World premier date","RU premier date","Digital premier date","Actors","Directors","Note"]


def csv_fixture(rows,encoding="utf-16",delimiter="\t",headers=HEADERS):
    stream=io.StringIO();writer=csv.DictWriter(stream,fieldnames=headers,delimiter=delimiter)
    writer.writeheader()
    for index,row in enumerate(rows):
        data={"backup_id":str(index+100),"Title":f"Synthetic work {index}","Original Title":f"Original {index}","Type":"Фильм","Year":"2020","Genres":"драма","My rating":"9",**row}
        writer.writerow({key:data.get(key,"") for key in headers})
    return stream.getvalue().encode(encoding)


class CSVAdapterTests(unittest.TestCase):
    def test_observed_utf16_tab_headers_and_types(self):
        data=csv_fixture([{}, {"Type":"Сериал"},{"Type":"Мультфильм"},{"Type":"Мультсериал"},{"Type":"Мультсериал","Genres":"аниме, приключения"},{"Type":"Фильм","Genres":"Аниме"}])
        rows,info=KinopoiskCSV().parse(data,20000)
        self.assertEqual([r["fields"]["category"] for r in rows],["movie","series","cartoon","cartoon","anime","anime"])
        self.assertEqual((info["encoding"],info["delimiter"],info["columns"]),("UTF-16 LE","TAB",27))
        self.assertTrue(all(r["fields"]["status"] is None and r["fields"]["description"]=="" for r in rows))
        self.assertFalse(any(key in rows[0]["fields"] for key in ("rating","My rating","Date","Actors","seasons")))

    def test_utf16_without_bom_and_utf8_are_supported(self):
        for encoding,delimiter in (("utf-16-le","\t"),("utf-8-sig",","),("utf-8",";")):
            rows,_=KinopoiskCSV().parse(csv_fixture([{}],encoding,delimiter),20000)
            self.assertEqual(rows[0]["fields"]["title"],"Original 0")

    def test_quoted_tabs_newlines_and_commas_remain_in_titles(self):
        title='Synthetic, "quoted"\twork\nnext line'
        rows,_=KinopoiskCSV().parse(csv_fixture([{"Title":title,"Original Title":""}]),20000)
        self.assertEqual(rows[0]["fields"]["title"],'Synthetic, "quoted" work next line')

    def test_year_ranges_use_start_year_and_can_be_empty(self):
        rows,info=KinopoiskCSV().parse(csv_fixture([{"Year":"2020-2026"},{"Year":"2021–2024"},{"Year":"2022—"},{"Year":""}]),20000)
        self.assertEqual([r["fields"]["release_year"] for r in rows],[2020,2021,2022,None])
        self.assertEqual(info["year_ranges"],3)
        for year in ("202x","9999","1799","2020-xx","20200"):
            with self.assertRaises(ValidationError):KinopoiskCSV().parse(csv_fixture([{"Year":year}]),20000)

    def test_unknown_type_is_unassigned_instead_of_guessed(self):
        rows,_=KinopoiskCSV().parse(csv_fixture([{"Type":"Something new"}]),20000)
        self.assertIsNone(rows[0]["fields"]["category"])
        self.assertFalse(rows[0]["include"])

    def test_backup_id_is_scoped_to_file_and_never_treated_as_imdb(self):
        data=csv_fixture([{"backup_id":"tt1234567"}])
        first=KinopoiskCSV().parse(data,20000)[0][0]
        again=KinopoiskCSV().parse(data,20000)[0][0]
        other=KinopoiskCSV().parse(csv_fixture([{"backup_id":"tt1234567","Title":"Another"}]),20000)[0][0]
        self.assertEqual(first["origin"],again["origin"])
        self.assertNotEqual(first["origin"],other["origin"])
        self.assertEqual(first["fields"]["source_provider"],"kinopoisk_csv")
        self.assertTrue(first["fields"]["source_id"].startswith("file:"))
        self.assertIsNone(first["fields"]["source_url"])

    def test_missing_headers_bad_encoding_and_record_limit_are_rejected(self):
        for data in (b"Const,Title,Year\ntt1234567,Test,2020",b"\xffbad",csv_fixture([{}],headers=["Title","Year"])):
            with self.assertRaises(ValidationError):KinopoiskCSV().parse(data,20000)
        with self.assertRaises(ValidationError):KinopoiskCSV().parse(csv_fixture([{},{}]),1)

    def test_unknown_category_can_be_fixed_in_preview_without_network(self):
        with tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp") as folder:
            folder=Path(folder);path=folder/"synthetic.csv";path.write_bytes(csv_fixture([{"Type":"Unknown"}]))
            api=LibraryAPI(folder/"library.sqlite3",ROOT)
            api._transfer_picker=lambda *args:path
            preview=api.prepare_library_import("csv")["data"]
            self.assertEqual((preview["counts"]["review"],preview["counts"]["selected"]),(1,0))
            token=preview["token"]
            forced=api.review_library_import(token,0,[{"index":0,"include":True}])["data"]
            self.assertEqual(forced["counts"]["selected"],0)
            # A fresh preview with a category review, without an explicit include override.
            preview=api.prepare_library_import("csv")["data"];token=preview["token"]
            fixed=api.review_library_import(token,0,[{"index":0,"category":"anime"}])["data"]
            self.assertEqual(fixed["counts"]["selected"],1)
            result=api.confirm_library_import(token,fixed["revision"],True)
            self.assertTrue(result["ok"],result)
            item=api.get_library()["data"]["items"][0]
            self.assertEqual(item["category"],"anime")
            self.assertIsNone(item["status"])
            self.assertFalse(item["has_cover"])


if __name__=="__main__":unittest.main()
