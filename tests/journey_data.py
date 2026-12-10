"""Offline collection files with mixed titles. No personal exports are read."""
import csv
import io
from pathlib import Path


def prepare(folder):
    files=Path(folder)/"files";files.mkdir(exist_ok=True)
    def write(name,headers,rows,delimiter=",",encoding="utf-8-sig"):
        text=io.StringIO(newline="");writer=csv.writer(text,delimiter=delimiter);writer.writerow(headers);writer.writerows(rows)
        (files/name).write_bytes(text.getvalue().encode(encoding))
    write("imdb.csv",["Const","Your Rating","Title","Original Title","Title Type","Year","Genres"],[["tt0114709",9,"История игрушек","Toy Story","movie",1995,"Animation, Adventure"],["tt15239678",8,"Дюна: Часть вторая","Dune: Part Two","movie",2024,"Adventure, Sci-Fi"],["tt11280740",10,"Разделение","Severance","tvSeries",2022,"Drama"]])
    write("kinopoisk.csv",["backup_id","Title","Original Title","Type","Year","Genres"],[[1,"Унесённые призраками","Spirited Away","Мультфильм",2001,"аниме, фэнтези"],[2,"Тёмный рыцарь","The Dark Knight","Фильм",2008,"боевик, драма"]],delimiter="\t",encoding="utf-16")
    games=["Hades","Portal 2","The Witcher 3: Wild Hunt","Disco Elysium","Horizon Zero Dawn","Ghost of Tsushima","Forza Horizon 5","Halo Infinite","Control","Cyberpunk 2077"]
    rows=[]
    for index in range(310):
        title=games[index] if index<len(games) else f"Archive game {index+1:03d}"
        year=[2020,2011,2015,2019,2017,2020,2021,2021,2019,2020][index] if index<len(games) else 2020+index%5
        rows.append([title,"Steam" if index%3==0 else "GOG" if index%3==1 else "Epic Games",year,"Owned","local-"+str(index),"uuid-"+str(index)])
    rows.extend([["Hades","PlayStation",2020,"Owned","ps-local","ps-uuid"],["Hades","Xbox",2020,"Owned","xbox-local","xbox-uuid"]])
    # Hades' first row is also year 2020, so all three store rows describe one work.
    write("playnite.csv",["Name","Source","ReleaseDate","CompletionStatus","GameId","Id"],rows)
    write("galaxy.csv",["title","originalTitle","platformList","releaseDate","gameMins"],[["Hades","Hades","['gog', 'epic games']","2020-09-17",900],["Portal 2","Portal 2","Steam;GOG","2011-04-19",120]])
    write("steam-id.csv",["Title","AppID","Store"],[["Portal 2",620,"Steam"]])
    (files/"console-games.txt").write_text("Ghost of Tsushima\nForza Horizon 5\nBloodborne\nBloodborne\n",encoding="utf-8")
    (files/"broken.csv").write_text('Name,Store\n"Unfinished,Steam',encoding="utf-8")
    return {"directory":str(files),"files":[p.name for p in files.iterdir()]}
