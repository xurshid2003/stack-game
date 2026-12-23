"""Builds the Skanvord levels from the word lists below. The game server does not run this file.

    python skanvord_make.py uz ru en      writes skanvord_uz.json, skanvord_ru.json, skanvord_en.json

A line of a list is word=question; a question that starts with @ is a picture.
Levels that are already published must not change, because players' progress refers to them:
the script keeps the levels of an existing file and only adds new ones up to LEVELS.
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEVELS = 15
TRIES = 1000

UZ = """
olma=@🍎;anor=Donalari qizil meva;uzum=@🍇;nok=@🍐;limon=@🍋;banan=@🍌;qovun=@🍈;tarvuz=@🍉;gilos=@🍒;sabzi=@🥕;piyoz=Kesganda yig‘latadi
non=Dasturxon ko‘rki;tuz=Sho‘r ziravor;choy=Piyolada ichiladi;palov=To‘y taomi;manti=Bug‘da pishadi;somsa=Tandirda pishadi;asal=@🍯
suv=Hayot manbai;sut=Sigir beradi;qatiq=Ivitilgan sut;tuxum=@🥚;pishloq=@🧀;shakar=Choyni shirin qiladi;mushuk=@🐱;sigir=@🐄;tuya=@🐫
echki=@🐐;quyon=@🐰;ayiq=@🐻;sher=@🦁;fil=@🐘;ilon=@🐍;baliq=@🐟;bo‘ri=@🐺;tulki=@🦊;maymun=@🐒;tovuq=@🐔;xo‘roz=Tongda qichqiradi
o‘rdak=@🦆;burgut=@🦅;boyqush=@🦉;ari=@🐝;kapalak=@🦋;toshbaqa=@🐢;akula=@🦈;chumoli=@🐜;quyosh=@☀️;yulduz=@⭐;bulut=@☁️
qor=Qishda yog‘adi;yomg‘ir=@🌧️;shamol=Daraxtni tebratadi;olov=@🔥;tog‘=@⛰️;daryo=Amu yoki Sir;dengiz=Suvi sho‘r;cho‘l=Suvsiz qumli yer
orol=Atrofi suv;o‘rmon=Daraxtlar makoni;gul=@🌹;lola=Bahorgi qizil gul;barg=@🍁;daraxt=@🌳;bahor=Navro‘z fasli;yoz=Eng issiq fasl
kuz=Xazon fasli;qish=Eng sovuq fasl;tong=Kun boshi;tun=Qorong‘i payt;ona=Allani kim aytadi?;ota=Oila boshlig‘i;aka=Yoshi katta og‘a
uka=Yoshi kichik ini;opa=Yoshi katta egachi;bobo=Otaning otasi;buvi=Onaning onasi;xola=Onaning singlisi;amaki=Otaning ukasi;tog‘a=Onaning ukasi
do‘st=Yaqin o‘rtoq;mehmon=Uyga tashrif buyuradi;ko‘z=@👁️;quloq=@👂;burun=@👃;til=So‘zlash a’zosi;tish=@🦷;qo‘l=Besh barmoqli;yurak=@❤️
soch=Boshda o‘sadi;oyoq=@🦶;suyak=@🦴;eshik=@🚪;kalit=@🔑;stol=Atrofida o‘tirishadi;stul=@🪑;gilam=Polga to‘shaladi;lampa=@💡;soat=@⌚
oyna=Aksni ko‘rsatadi;qozon=Osh damlanadi;pichoq=@🔪;qoshiq=@🥄;piyola=Choy idishi;kitob=@📖;qalam=@✏️;daftar=Unga yoziladi
maktab=O‘quvchilar joyi;dars=45 daqiqa davom etadi;ustoz=Shogirdga o‘rgatadi;sumka=@👜;shim=@👖;etik=@👢;do‘ppi=Milliy bosh kiyim
ro‘mol=Ayol boshiga o‘raydi;soyabon=@☂️;uzuk=@💍;toj=@👑;mashina=@🚗;poyezd=@🚆;kema=@🚢;raketa=@🚀;avtobus=@🚌;yo‘l=Mashinalar yuradi
ko‘prik=Daryo ustidan o‘tadi;shahar=Buxoro yoki Xiva;bozor=Savdo joyi;toshkent=Poytaxtimiz;xiva=Ichan qal’a shahri;buxoro=Minorai Kalon shahri
navoiy=«Xamsa» muallifi;temur=Buyuk sohibqiron;registon=Samarqand maydoni;paxta=Oq oltin;ipak=Pilladan olinadi;oltin=Qimmatbaho sariq metall
temir=Zanglaydigan metall;tosh=@🪨;sham=@🕯️;koptok=@⚽;shaxmat=@♟️;kurash=Halol yoki yonbosh;doira=Zarbli milliy cholg‘u;dutor=Ikki torli cholg‘u
gitara=@🎸;raqs=@💃;kino=@🎬;teatr=Spektakl joyi;bayroq=@🚩;sovg‘a=@🎁;robot=@🤖;telefon=@📱;pul=@💵;bir=Eng kichik natural son;yuz=O‘n karra o‘n
ming=O‘n karra yuz;hafta=Yetti kun;asr=Yuz yil;yil=O‘n ikki oy;baxt=Shodlik va omad;tush=Uyquda ko‘riladi;ertak=«Zumrad va Qimmat»;orzu=Ezgu istak
"""

RU = """
яблоко=@🍎;груша=@🍐;лимон=@🍋;банан=@🍌;арбуз=@🍉;виноград=@🍇;вишня=@🍒;морковь=@🥕;лук=Заставляет плакать;хлеб=@🍞;сыр=@🧀;мед=@🍯
соль=Белая приправа;чай=Заваривают в чайнике;суп=Первое блюдо;борщ=Свекольный суп;каша=Блюдо из крупы;плов=Рис с мясом в казане;яйцо=@🥚
торт=@🎂;кот=@🐱;собака=@🐶;корова=@🐄;коза=@🐐;заяц=@🐰;волк=@🐺;лиса=@🦊;медведь=@🐻;лев=@🦁;слон=@🐘;тигр=@🐯;змея=@🐍;рыба=@🐟
утка=@🦆;орел=@🦅;сова=@🦉;петух=@🐓;пчела=@🐝;муравей=@🐜;паук=@🕷️;акула=@🦈;кит=@🐋;краб=@🦀;верблюд=@🐫;зебра=@🦓;панда=@🐼
солнце=@☀️;луна=@🌙;звезда=@⭐;облако=@☁️;дождь=@🌧️;снег=Падает зимой;ветер=Качает деревья;огонь=@🔥;гора=@⛰️;река=Волга или Нева
море=Черное или Красное;озеро=Байкал;остров=Суша среди воды;лес=Много деревьев;роза=@🌹;лист=@🍁;дерево=@🌳;весна=Следует за зимой
лето=Время жары;осень=Пора листопада;зима=Время морозов;утро=Начало дня;ночь=Темное время суток;радуга=@🌈;мама=Самая родная;папа=Муж мамы
брат=Сын тех же родителей;сестра=Дочь тех же родителей;дед=Отец отца;внук=Сын сына;друг=Познается в беде;гость=Его ждут к столу;глаз=@👁️
ухо=@👂;нос=@👃;рот=@👄;зуб=@🦷;рука=На ней пять пальцев;сердце=@❤️;нога=@🦶;кость=@🦴;мозг=@🧠;дом=@🏠;дверь=@🚪;ключ=@🔑
стол=За ним обедают;стул=@🪑;ковер=Лежит на полу;лампа=@💡;часы=@⌚;окно=Стекло в стене;нож=@🔪;ложка=@🥄;книга=@📖;ручка=@🖊️
школа=Там учат детей;урок=Длится 45 минут;сумка=@👜;шапка=Греет голову;сапог=@👢;зонт=@☂️;кольцо=@💍;корона=@👑;машина=@🚗;поезд=@🚆
корабль=@🚢;ракета=@🚀;автобус=@🚌;самолет=@✈️;мост=Перекинут через реку;город=Казань или Самара;рынок=Место торговли;москва=Столица России
пушкин=Автор «Онегина»;гагарин=Первый космонавт;театр=Место спектаклей;кино=@🎬;золото=Драгоценный металл;железо=Металл, что ржавеет
камень=@🪨;свеча=@🕯️;мяч=@⚽;шахматы=@♟️;хоккей=@🏒;гитара=@🎸;скрипка=@🎻;танец=@💃;флаг=@🚩;подарок=@🎁;робот=@🤖;телефон=@📱
деньги=@💵;сто=Десять раз по десять;век=Сто лет;год=Двенадцать месяцев;неделя=Семь дней;час=Шестьдесят минут;сон=Видят ночью
сказка=«Репка» или «Колобок»;мечта=Заветное желание;якорь=@⚓;елка=@🎄;маяк=Светит кораблям;ноль=Меньше единицы;атом=Частица вещества
нота=@🎵;опера=Спектакль, где поют;эхо=Отклик в горах;юла=Игрушка, что вертится;ива=Плакучее дерево;оса=Полосатая, но не пчела
"""

EN = """
apple=@🍎;pear=@🍐;lemon=@🍋;banana=@🍌;melon=@🍈;grapes=@🍇;cherry=@🍒;carrot=@🥕;onion=It makes you cry;bread=@🍞;cheese=@🧀;honey=@🍯
salt=White seasoning;tea=Drink from a pot;soup=Eaten with a spoon;rice=Grain in sushi;egg=@🥚;cake=@🎂;cat=@🐱;dog=@🐶;cow=@🐄;goat=@🐐
rabbit=@🐰;wolf=@🐺;fox=@🦊;bear=@🐻;lion=@🦁;elephant=@🐘;tiger=@🐯;snake=@🐍;fish=@🐟;duck=@🦆;eagle=@🦅;owl=@🦉;bee=@🐝;ant=@🐜
spider=@🕷️;shark=@🦈;whale=@🐋;crab=@🦀;camel=@🐫;zebra=@🦓;panda=@🐼;sun=@☀️;moon=@🌙;star=@⭐;cloud=@☁️;rain=@🌧️;snow=Winter blanket
wind=It moves the trees;fire=@🔥;mountain=@⛰️;river=Nile or Thames;sea=Salt water;lake=Water with land around;island=Land with water around
forest=Many trees;rose=@🌹;leaf=@🍁;tree=@🌳;spring=Season after winter;summer=Hottest season;autumn=Leaves fall then;winter=Coldest season
night=Dark hours;rainbow=@🌈;mother=Dad’s wife;father=Mum’s husband;sister=Not a brother;uncle=Father’s brother;aunt=Mother’s sister
friend=A pal;guest=One you invite home;eye=@👁️;ear=@👂;nose=@👃;mouth=@👄;tooth=@🦷;hand=It has five fingers;heart=@❤️;foot=@🦶
bone=@🦴;brain=@🧠;house=@🏠;door=@🚪;key=@🔑;table=You dine at it;chair=@🪑;carpet=It covers the floor;lamp=@💡;clock=@⏰
window=Glass in a wall;knife=@🔪;spoon=@🥄;book=@📖;pencil=@✏️;school=Pupils go there;lesson=Teacher gives it;bag=@👜;hat=@🎩;boot=@👢
umbrella=@☂️;ring=@💍;crown=@👑;car=@🚗;train=@🚆;ship=@🚢;rocket=@🚀;bus=@🚌;plane=@✈️;bridge=It crosses a river;city=Rome or Tokyo
market=Place of trade;london=Big Ben is there;paris=Eiffel Tower city;egypt=Land of pyramids;newton=He explained gravity;gold=First place medal
iron=Metal that rusts;stone=@🪨;candle=@🕯️;ball=@⚽;chess=@♟️;hockey=@🏒;guitar=@🎸;violin=@🎻;dance=@💃;flag=@🚩;gift=@🎁;robot=@🤖
phone=@📱;money=@💵;ten=Two times five;zero=Less than one;year=Twelve months;week=Seven days;hour=Sixty minutes;dream=Seen while asleep
anchor=@⚓;atom=Tiny bit of matter;note=@🎵;opera=A play that is sung;echo=Reply in the hills;ice=Frozen water;oil=Fuel from a well
ink=It fills a pen;nest=Home of a bird;king=Chess piece to save;queen=King’s wife;actor=He plays on stage;garden=Flowers grow there
"""


# Long words of the questions, with the places where they may be divided to fit a small square.
BREAKS = """
Daraxt-lar Dastur-xon Ivitil-gan Mashina-lar O‘quv-chilar Poytax-timiz Qimmat-baho Samar-qand Shogird-ga Zang-laydi-gan bosh-lig‘i
damla-nadi ko‘ri-ladi ko‘rsa-tadi o‘rga-tadi o‘tiri-shadi qichqi-radi sohib-qiron tebra-tadi to‘sha-ladi yig‘la-tadi
«Коло-бок» «Оне-гина» Двенад-цать Драго-ценный Завари-вают Застав-ляет Переки-нут Позна-ется Полоса-тая, Свеколь-ный Спек-такль,
Шесть-десят космо-навт листо-пада роди-телей спектак-лей ex-plained season-ing
"""


def pack(word, lang):
    if lang == "uz":
        for a, b in (("o‘", "ö"), ("g‘", "ğ"), ("sh", "w"), ("ch", "c")):
            word = word.replace(a, b)
    return word


def words(lang):
    out, parts = {}, {b.replace("-", ""): b.replace("-", "\u00ad") for b in BREAKS.split()}
    for item in {"uz": UZ, "ru": RU, "en": EN}[lang].replace("\n", ";").split(";"):
        if item.strip():
            word, question = item.strip().split("=", 1)
            word = pack(word, lang)
            if word in out or len(word) < 3 or not word.isalpha():
                raise SystemExit("Wrong or repeated word: " + item)
            out[word] = " ".join(parts.get(x, x) for x in question.split(" "))
    return out


class Layout:
    """Letters and question squares. A question stands next to the first letter of its word."""

    def __init__(self, rows, cols):
        self.rows, self.cols = rows, cols
        self.cells, self.quiz, self.placed = {}, set(), []

    def inside(self, r, c):
        return 0 <= r < self.rows and 0 <= c < self.cols

    def fit(self, word, r, c, d):
        """Number of crossings and the best square for the question, or None."""
        dr, dc = (1, 0) if d else (0, 1)
        n = len(word)
        if not self.inside(r, c) or not self.inside(r + dr * (n - 1), c + dc * (n - 1)):
            return None
        if (r - dr, c - dc) in self.cells or (r + dr * n, c + dc * n) in self.cells:
            return None
        crossings = 0
        for i, letter in enumerate(word):
            p = (r + dr * i, c + dc * i)
            if p in self.quiz:
                return None
            if p in self.cells:
                if self.cells[p] != letter:
                    return None
                crossings += 1
            elif (p[0] + dc, p[1] + dr) in self.cells or (p[0] - dc, p[1] - dr) in self.cells:
                return None
        places = [(r - 1, c, "D"), (r, c - 1, "DR"), (r, c + 1, "DL")] if d else [(r, c - 1, "R"), (r - 1, c, "RD"), (r + 1, c, "RU")]
        free = [p for p in places if self.inside(p[0], p[1]) and p[:2] not in self.cells and p[:2] not in self.quiz]
        return (crossings, free[0]) if free else None

    def put(self, word, r, c, d, place):
        for i, letter in enumerate(word):
            self.cells[(r + i, c) if d else (r, c + i)] = letter
        self.quiz.add(place[:2])
        self.placed.append([word, r, c, d, place])

    def used(self):
        return len(self.cells) + len(self.quiz)


def attempt(rows, cols, pool, uses, rng):
    lay = Layout(rows, cols)
    first = rng.choice([w for w in pool if len(w) <= cols - 1])
    lay.put(first, *((0, 1, 0, (0, 0, "R")) if rng.random() < .5 else (1, 0, 1, (0, 0, "D"))))
    left = [w for w in pool if w != first]
    while True:
        best = None
        for word in left:
            for (r, c), letter in list(lay.cells.items()):
                for i, x in enumerate(word):
                    if x != letter:
                        continue
                    for d in (0, 1):
                        r0, c0 = (r - i, c) if d else (r, c - i)
                        found = lay.fit(word, r0, c0, d)
                        if found and found[0] < len(word):
                            score = found[0] * 5 + len(word) * .7 - uses[word] * 4 + (2 if len(found[1][2]) == 1 else 0) + rng.random() * 4
                            if best is None or score > best[0]:
                                best = (score, word, r0, c0, d, found[1])
        if not best:
            return lay
        lay.put(*best[1:])
        left.remove(best[1])


def level(rows, cols, table, uses, rng):
    best = None
    for _ in range(TRIES):
        pool = sorted(table, key=lambda w: uses[w] + rng.random() * .9)[:60]
        lay = attempt(rows, cols, pool, uses, rng)
        score = lay.used() - 2 * sum(uses[p[0]] for p in lay.placed)
        if best is None or score > best[0]:
            best = (score, lay)
    lay, out = best[1], []
    taken = set(lay.cells) | lay.quiz
    for word, r, c, d, (qr, qc, arrow) in lay.placed:
        uses[word] += 1
        size, question = 1, table[word]
        if question[0] == "@":            # a picture grows to 2x2 where there is room
            for a, b in ((qr, qc), (qr - 1, qc), (qr, qc - 1), (qr - 1, qc - 1)):
                square = {(a, b), (a + 1, b), (a, b + 1), (a + 1, b + 1)}
                if all(lay.inside(*p) for p in square) and not (square - {(qr, qc)}) & taken:
                    taken |= square
                    qr, qc, size = a, b, 2
                    break
        out.append([word, question, r, c, d, qr, qc, size, arrow])
    out.sort(key=lambda w: (w[2], w[3], w[4]))
    return {"rows": rows, "cols": cols, "words": out}, lay.used()


def main(lang):
    table, path = words(lang), ROOT / f"skanvord_{lang}.json"
    levels = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    uses = dict.fromkeys(table, 0)
    for old in levels:
        for w in old["words"]:
            w[1] = table.get(w[0], w[1])      # the text of a question may be corrected
            if w[0] in uses:
                uses[w[0]] += 1
    rng, info = random.Random(f"{lang}-{len(levels)}"), []
    while len(levels) < LEVELS:
        rows, cols = (8, 7) if len(levels) < 3 else (10, 8)
        made, used = level(rows, cols, table, uses, rng)
        levels.append(made)
        info.append(f"{len(made['words'])}w/{100 * used // (rows * cols)}%")
    path.write_text("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in levels) + "\n]\n", encoding="utf-8")
    print(lang, len(table), "words;", " ".join(info), "; unused:", sum(not v for v in uses.values()), "most used:", max(uses.values()))


if __name__ == "__main__":
    for name in sys.argv[1:]:
        main(name)
