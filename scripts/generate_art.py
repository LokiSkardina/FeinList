"""Original, offline SVG illustrations for the disposable demo collection."""

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "web/assets"


def svg(name, body, top="#1b2430", bottom="#090c10", width=600, height=900):
    OUT.mkdir(parents=True, exist_ok=True)
    document = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
    <defs>
      <linearGradient id="bg" x2="0.7" y2="1"><stop stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient>
      <radialGradient id="glow"><stop stop-color="#ffe4ad" stop-opacity=".8"/><stop offset="1" stop-color="#e9a568" stop-opacity="0"/></radialGradient>
      <linearGradient id="gold" x2=".7" y2="1"><stop stop-color="#ffe6a1"/><stop offset=".5" stop-color="#b27d36"/><stop offset="1" stop-color="#4c3d25"/></linearGradient>
      <linearGradient id="mist" x2="0" y2="1"><stop stop-color="#bed8cd" stop-opacity="0"/><stop offset="1" stop-color="#bed8cd" stop-opacity=".8"/></linearGradient>
      <filter id="blur"><feGaussianBlur stdDeviation="18"/></filter>
      <filter id="grain"><feTurbulence baseFrequency=".7" numOctaves="3" stitchTiles="stitch"/></filter>
    </defs>
    <rect width="100%" height="100%" fill="url(#bg)"/>
    {body}
    <rect width="100%" height="100%" opacity=".045" filter="url(#grain)"/>
    </svg>'''
    (OUT / f"{name}.svg").write_text(document, encoding="utf-8")


def text(value, y=745, size=50, color="#ece7df", spacing=7, weight=400):
    return f'<text x="300" y="{y}" text-anchor="middle" fill="{color}" font-family="Segoe UI, sans-serif" font-size="{size}" font-weight="{weight}" letter-spacing="{spacing}">{value}</text>'


def stars(seed=0, color="#e6e4ce"):
    return "".join(f'<circle cx="{(i * 137 + seed * 31) % 600}" cy="{(i * 73 + seed * 67) % 620}" r="{.6 + i % 3 * .4}" fill="{color}" opacity="{.15 + i % 5 * .1}"/>' for i in range(55))


def city(color, offset=0):
    return "".join(f'<rect x="{i * 43 - 15}" y="{250 + (i * 139 + offset) % 260}" width="{25 + i % 3 * 10}" height="550" fill="{color}"/>' for i in range(15))


def main():
    svg("dune", '''<circle cx="340" cy="278" r="220" fill="url(#glow)"/><circle cx="340" cy="278" r="134" fill="#d9a36b"/>
      <path d="M0 500Q190 320 600 440V900H0" fill="#9e6947"/><path d="M0 600Q310 400 600 560V900H0" fill="#65452f"/>
      <path d="M0 640Q170 610 600 730V900H0" fill="#2b2925"/><path d="M0 640Q200 605 600 730" fill="none" stroke="#c9945d" stroke-width="2"/>
      <path d="m297 558 8-25 8 25 8 25h-29Z" fill="#1a1f1e"/><circle cx="305" cy="530" r="5" fill="#202322"/>
      ''' + text("D U N E", 770, 68, spacing=12) + text("P A R T   T W O", 815, 15, spacing=5), "#454037", "#171c1d")
    svg("blade", '''<circle cx="350" cy="340" r="290" fill="#bd6144" opacity=".33" filter="url(#blur)"/>
      <circle cx="350" cy="340" r="150" fill="#d79b6d" opacity=".45"/>''' + city("#49333c", 80) + city("#252532", 230) + '''
      <path d="M440 130v540" stroke="#ec897f" stroke-width="12"/><path d="M450 130v540" stroke="#dc8d76" opacity=".3" stroke-width="23"/>
      <path d="M0 650h600v250H0" fill="#131c25"/><path d="m270 650 35-140 35 140" fill="#151b23"/>
      <path d="M0 695h600M130 650l-50 250M450 650l70 250" stroke="#d1876d" opacity=".2"/>
      ''' + text("BLADE RUNNER", 752, 35, spacing=2) + text("2 0 4 9", 805, 27, color="#bc8c75", spacing=12), "#513b42", "#111e2c")
    svg("interstellar", stars(3) + '''<ellipse cx="300" cy="378" rx="245" ry="68" fill="#d7b68b" opacity=".25" filter="url(#blur)"/>
      <ellipse cx="300" cy="378" rx="255" ry="29" fill="none" stroke="#b8a184" stroke-width="10"/>
      <circle cx="300" cy="370" r="125" fill="#090e13" stroke="#e7d2ae" stroke-width="5"/>
      <path d="M41 381Q300 444 558 381" fill="none" stroke="#f6e5c8" stroke-width="9"/>
      <path d="M0 667Q230 595 600 675V900H0" fill="#2c3b46"/><path d="M0 700 180 650 350 700 600 670" fill="none" stroke="#637b83" stroke-width="2"/>
      ''' + text("INTERSTELLAR", 785, 33, spacing=5) + text("BEYOND OUR STARS", 830, 12, color="#83949f", spacing=4), "#18232f", "#0a1019")
    svg("arrival", '''<circle cx="350" cy="300" r="270" fill="#c6c6ab" opacity=".17" filter="url(#blur)"/>
      <path d="M330 120C183 174 196 450 330 514C394 473 394 185 330 120Z" fill="#222d2c"/><path d="M330 120C240 232 243 421 330 514" fill="none" stroke="#4b5550" stroke-width="2"/>
      <path d="M0 455Q200 430 600 490V900H0" fill="url(#mist)"/>
      <path d="M0 610 100 552 210 609 340 563 600 640V900H0" fill="#384642"/><path d="M0 660Q300 590 600 677V900H0" fill="#233534"/>
      ''' + text("A R R I V A L", 780, 40, spacing=7), "#677169", "#1d3434")
    svg("severance", '''<path d="M0 0 195 190v350L0 900Z" fill="#2d5551"/><path d="m600 0-195 190v350l195 360Z" fill="#406c65"/>
      <path d="M195 190h210v350H195Z" fill="#173e3b"/><path d="M255 295h90v245h-90Z" fill="#0c2729"/>
      <path d="M0 0 195 190h210L600 0" fill="#9cbbb0"/><path d="M0 900 195 540h210l195 360" fill="#1d3537"/>
      <path d="M280 40h40v130h-40Z" fill="#d5e0c9"/><path d="M288 210h24v65h-24Z" fill="#d5e0c9"/>
      <path d="m289 557 5-75h15l8 75Z" fill="#0b2024"/><circle cx="301" cy="474" r="10" fill="#0b2024"/>
      ''' + text("SEVERANCE", 762, 38, spacing=6) + text("A WORK / LIFE BALANCE", 811, 12, color="#91afa6", spacing=3), "#49756d", "#142b30")
    svg("dark", '''<circle cx="300" cy="330" r="240" fill="url(#glow)" opacity=".22"/><circle cx="300" cy="330" r="155" fill="#bcb899"/><circle cx="310" cy="322" r="153" fill="#172521"/>
      <path d="M0 700 75 200 150 700 205 330 280 700 440 260 540 700 590 400 650 800" fill="#14211e"/>
      <path d="M245 690 300 550 355 690" fill="#b2a242"/><path d="M300 650V550" stroke="#4b4931" stroke-width="2"/>
      ''' + text("D A R K", 790, 59, color="#d3d2bc", spacing=12), "#354038", "#0d1917")
    svg("spirited", '''<circle cx="420" cy="210" r="89" fill="#e3bfa1"/><path d="M0 540Q100 290 260 450Q450 320 600 490V900H0" fill="#153c3d"/>
      <rect x="125" y="350" width="350" height="270" fill="#7f3d38"/><rect x="153" y="290" width="294" height="70" fill="#ae6a4e"/>
      <path d="m90 360 210-130 210 130Z" fill="#324d48"/><path d="m120 290 180-100 180 100Z" fill="#2b4743"/>
      <path d="M110 470h380l-50-50H160Z" fill="#253f3f"/>
      <g fill="#e7b573"><rect x="160" y="370" width="35" height="42"/><rect x="220" y="370" width="35" height="42"/><rect x="285" y="370" width="35" height="42"/><rect x="350" y="370" width="35" height="42"/><rect x="410" y="370" width="30" height="42"/><rect x="255" y="480" width="90" height="140"/></g>
      <path d="M0 650h600v250H0" fill="#142d33"/><path d="M245 650q55 20 110 0m-100 25h85m-70 26h55" fill="none" stroke="#be8c65" stroke-width="5" opacity=".5"/>
      ''' + text("SPIRITED", 767, 40, spacing=6) + text("AWAY", 817, 35, spacing=12), "#345e62", "#142b35")
    svg("bebop", stars(11) + '''<circle cx="480" cy="230" r="180" fill="#b66048"/><path d="M0 350 600 180v140L0 490Z" fill="#aa503c"/>
      <path d="m160 455 285-80-75 70 80 23-165 35-35-26Z" fill="#dcd2b9"/><path d="m160 455 285-80-100 58-96 21Z" fill="#867f70"/>
      <path d="m160 455-80 30 110-9" fill="#e6a06f"/><path d="M0 610h600v290H0" fill="#15232c"/>
      ''' + text("COWBOY", 725, 52, color="#e5cfaa", spacing=3) + text("BEBOP", 790, 57, color="#d58567", spacing=5) + text("SEE YOU SPACE COWBOY...", 845, 11, color="#848a89", spacing=2), "#2e3b43", "#111e2a")
    svg("spider", '''<path d="M0 0h600v900H0" fill="#4d264f"/><circle cx="400" cy="360" r="220" fill="#ba647a"/>
      <path d="m0 0 600 600M0 220l600 580M280 0l320 320" stroke="#e4a08d" stroke-width="2" opacity=".4"/>
      <g transform="rotate(-17 300 450)">''' + city("#222b4c", 71) + '''</g>
      <path d="m390 100-66 227-38 61 21 54 36-33 8-65 54-238" fill="#20253a"/>
      <path d="m288 389-80 115-20 85 28-38 99-109 92 41 14-18-92-73Z" fill="#c65c6b"/>
      <path d="M0 680h600v220H0" fill="#27223e"/>
      ''' + text("SPIDER–MAN", 744, 44, spacing=2) + text("ACROSS THE SPIDER–VERSE", 799, 16, color="#d48d99", spacing=2), "#6e395e", "#202139")
    svg("soul", '''<circle cx="300" cy="355" r="260" fill="#537f9b" opacity=".25" filter="url(#blur)"/>
      <path d="M0 450Q300 350 600 450V610Q300 700 0 610Z" fill="#182b4d"/>
      <g transform="translate(50 535) rotate(-10)"><path d="M0 0h510v95H0" fill="#c1cfc9"/>
      <path d="M43 0v95m43-95v95m43-95v95m43-95v95m43-95v95m43-95v95m43-95v95m43-95v95m43-95v95m43-95v95m43-95v95" stroke="#496480" stroke-width="3"/>
      <path d="M30 0v60m45-60v60m85-60v60m45-60v60m43-60v60m85-60v60m45-60v60" stroke="#182c4d" stroke-width="20"/></g>
      <path d="M235 390Q180 245 265 205Q345 160 360 270Q370 380 325 399Z" fill="#94c5cb"/><ellipse cx="277" cy="265" rx="8" ry="12" fill="#2e4868"/><ellipse cx="313" cy="265" rx="8" ry="12" fill="#2e4868"/>
      ''' + text("S O U L", 786, 75, color="#d1e0d9", spacing=4), "#375776", "#182743")
    svg("elden", stars(7, "#c3a466") + '''<ellipse cx="300" cy="390" rx="210" ry="250" fill="url(#glow)" opacity=".28"/>
      <path d="M300 650 288 320 180 180m110 200L400 190M290 410 120 300m180 0 60-180m-64 220L190 100m110 230L470 220" fill="none" stroke="url(#gold)" stroke-width="10"/>
      <path d="M182 180 110 100m80 90 10-130m200 130 55-120m-53 120 125-20M120 300l-75-90m145-110-70-50m240 70 20-70" fill="none" stroke="#a4884b" stroke-width="4"/>
      <g fill="none" stroke="#c0a05e" stroke-width="3" opacity=".7"><circle cx="300" cy="375" r="110"/><circle cx="300" cy="470" r="110"/><path d="M300 210v390M225 620h150"/></g>
      <path d="M0 665 130 600 260 640 380 590 600 670V900H0" fill="#1a2727"/>
      ''' + text("ELDEN RING", 785, 49, color="#cdb37c", spacing=2) + text("THE LANDS BETWEEN", 831, 12, color="#8b886a", spacing=4), "#3d4538", "#101e21")
    svg("death", '''<path d="M0 370 180 180 270 340 390 140 600 420V900H0" fill="#65817d"/><path d="m180 180 90 160-65-34-48-34-60 45Zm210-40 150 240-98-68-40-87-52 37Z" fill="#a7b7a9"/>
      <path d="M0 470 130 370 350 460 600 340V900H0" fill="#354e4b"/><path d="M0 530Q300 380 600 540V900H0" fill="#253c3b"/>
      <path d="M280 900Q420 650 300 460Q410 690 470 900" fill="#819b92"/>
      <path d="M310 340V0m18 330V0m65 155V0" stroke="#3e5857" stroke-width="2" opacity=".5"/>
      <path d="m300 580 7-52h18l11 52m-28-52 2-21 14-1 3 21" stroke="#172c30" stroke-width="8" fill="#253136"/>
      ''' + text("DEATH", 748, 43, spacing=11) + text("STRANDING", 808, 40, spacing=6), "#9caea1", "#243d3c")
    svg("control", '''<circle cx="300" cy="340" r="240" fill="#b94c41" opacity=".5" filter="url(#blur)"/>
      <path d="M65 200h470L300 600Z" fill="#a94f43"/><path d="M125 230h350L300 530Z" fill="#db8a6b"/><path d="M165 250h270L300 482Z" fill="#b44f43"/>
      <path d="M0 0h100v900H0m500-900h100v900H500" fill="#2b2e30"/><path d="M0 655 300 590 600 655V900H0" fill="#292b30"/>
      <path d="m280 643 8-85h24l14 85m-37-84 2-28h18l4 28" fill="#111c24"/><path d="m320 573 65-32" stroke="#111c24" stroke-width="12"/>
      ''' + text("CONTROL", 788, 63, color="#e2d5c7", spacing=1), "#683d3a", "#242a30")
    svg("hollow", '''<circle cx="300" cy="350" r="230" fill="#8ba7c4" opacity=".2" filter="url(#blur)"/>
      <path d="M0 0h150L90 400l90 300L0 900m600-900H450l60 400-90 300 180 200" fill="#162132"/>
      <path d="M0 500Q150 650 250 580M600 460Q450 590 370 530" fill="none" stroke="#4c6078" stroke-width="12"/>
      <path d="m250 555 18-139h65l19 139Z" fill="#273448"/><path d="M265 414Q230 370 248 315L269 340l-5-60 35 49 36-50-6 64 22-29Q373 390 333 415Z" fill="#cdd8db"/>
      <ellipse cx="282" cy="375" rx="9" ry="17" fill="#182538"/><ellipse cx="321" cy="375" rx="9" ry="17" fill="#182538"/><path d="m338 475 55 74" stroke="#99a6af" stroke-width="6"/>
      ''' + text("HOLLOW", 741, 42, spacing=6) + text("KNIGHT", 802, 46, spacing=8), "#263a53", "#101b30")
    svg("cyber", '''<path d="M0 0h600v900H0" fill="#b4ad58"/><circle cx="350" cy="330" r="240" fill="#d1be67"/>''' + city("#667d74", 150) + city("#274c50", 12) + '''
      <path d="m430 140-40 420m58-420-40 420" stroke="#c39c68" stroke-width="7"/>
      <path d="M0 640 600 560v340H0Z" fill="#16383f"/><path d="M0 665 600 585M0 680l600-80" stroke="#8ea286" stroke-width="3" opacity=".6"/>
      ''' + text("CYBERPUNK", 755, 46, color="#d1c176", spacing=1) + text("2 0 7 7", 810, 25, color="#8eaeaa", spacing=12), "#aaa756", "#173c42")
    svg("blank", '''<circle cx="300" cy="360" r="185" stroke="#74736b" stroke-width="1" fill="none"/><circle cx="300" cy="360" r="140" stroke="#5b5f5c" stroke-width="1" fill="none"/><path d="M270 300h78v19h-55v35h42v19h-42v53h-23Z" fill="#b3a48b"/>''' + text("YOUR NEXT STORY", 753, 19, color="#9a958b", spacing=4), "#3b4140", "#242a30")

    svg("hero-screen", '''<circle cx="935" cy="245" r="310" fill="url(#glow)" opacity=".8"/><circle cx="935" cy="245" r="176" fill="#d6a579"/>
      <circle cx="935" cy="245" r="176" fill="none" stroke="#f2c38f" stroke-opacity=".4" stroke-width="2"/>
      <path d="M0 530Q390 120 780 390Q1050 450 1300 280V650H0" fill="#8c6950"/>
      <path d="M0 580Q330 300 800 500Q1070 410 1300 475V650H0" fill="#5d4b3f"/>
      <path d="M0 650Q520 370 1300 650" fill="#322f2c"/><path d="M160 615Q630 395 1300 650" fill="none" stroke="#bc9267" stroke-opacity=".55" stroke-width="2"/>
      <path d="m940 498 8-42 10 42 8 15h-34Z" fill="#252a28"/><circle cx="949" cy="451" r="5" fill="#252a28"/>
      <path d="M770 125 1040 45" stroke="#d3b395" stroke-opacity=".15"/>
      <circle cx="1150" cy="88" r="2" fill="#cebea4"/><circle cx="745" cy="100" r="1.5" fill="#cebea4"/>''', "#49463e", "#2d3230", 1300, 650)
    svg("hero-games", '''<circle cx="910" cy="200" r="175" fill="#afc9b4" opacity=".15"/><circle cx="910" cy="200" r="134" fill="#b2c7b0" opacity=".35"/>
      <path d="m0 470 250-230 240 205 210-290 210 210 230-185 160 270V650H0" fill="#54746d"/>
      <path d="m700 155 108 108-73-12-35-50-47 27Zm440 25 95 105-47-13-54-44-36 18Z" fill="#aac0ad" opacity=".45"/>
      <path d="M0 530Q340 290 680 460L1000 350l300 180V650H0" fill="#345c57"/>
      <path d="M650 430h650v220H650" fill="url(#mist)" opacity=".3"/>
      <path d="M0 650 380 510 580 570 800 450 1300 625V650Z" fill="#203e3b"/>
      <path d="m810 440 8-42h15l8 42 12 14h-52Z" fill="#192f2f"/><circle cx="826" cy="392" r="6" fill="#192f2f"/><path d="m838 410 16 39" stroke="#9da98e" stroke-width="3"/>
      <path d="M1020 385v-75h13v-30h13v-33h15v33h15v30h13v75" fill="#496960"/>
      <path d="M900 180v-60m-30 30h60" stroke="#b8c4a0" stroke-width="2" opacity=".4"/>
      <circle cx="1070" cy="90" r="1.7" fill="#b8c4a0"/><circle cx="720" cy="105" r="1.5" fill="#b8c4a0"/>''', "#304c4b", "#142f31", 1300, 650)
    print(f"Created {len(list(OUT.glob('*.svg')))} local SVG assets")


if __name__ == "__main__":
    main()
