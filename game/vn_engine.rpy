# VN message, typewriter, gating, choice, and playback engine.
init -30 python:
    # ------------------------------------------------------------------
    # Message window
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Translation override (texts_ru.json / translations/).
    # The user translates texts_en_all.json (war -> {L-id: EN}) or
    # texts_jp_only.json (war -> {L-id: JP}, for JP-only wars) in an
    # external tool and drops the result as one file per war into
    # game/translations/ (modular: a war at a time, no single big file).
    # Each file is either {warId: {L-id: RU}} (the export format, as
    # written by vn_export_war) or {L-id: RU} (war id from the file name).
    # The legacy single game/texts_ru.json ({warId: {L-id: RU}}) still
    # loads too. The reader joins the source and the RU on (war, L-id)
    # into source -> RU and substitutes each dialogue line / choice
    # option before it is shown. The cache keeps the EN originals;
    # Fuyuki's cache already holds RU, so its lines find no EN key and
    # pass through unchanged. Keys are tag-stripped, so a parser
    # difference in colour tags cannot break the match. Loaded once per
    # session; restart to pick up edits.
    # ------------------------------------------------------------------
    import json as _json
    import re as _re
    import builtins as _builtins

    _vn_tag_re = _re.compile(r"\[[0-9a-fA-F]{6}\]|\[-\]")
    _vn_color_re = _re.compile(r"\{color=#[0-9a-fA-F]{6}\}|\{/color\}")
    # [servantName 602900:Assassin of Paraíso:Mochizuki Chiyome] --
    # id:hidden name:true name. The parser expands it to the true name;
    # normalise a raw tag the same way so a speaker name that still
    # carries the tag hits the plain "Mochizuki Chiyome" dictionary
    # entry instead of needing the technical tag as its own key.
    _vn_servant_name_re = _re.compile(r"\[servantName\s+([^\]]+)\]", _re.IGNORECASE)
    # True-name forms a [servantName ...] tag expands to (speaker and
    # inline variants seen in the scripts). The EN export stripped the
    # tag and left a gap ("I am , and ..."), so a displayed line with
    # the name inserted only matches its translation key after the name
    # is removed again -- vn_translate_text retries the lookup that way.
    _VN_SERVANT_NAME_FORMS = (
        "Mochizuki Chiyome...", "Mochizuki Chiyome", "Lady Mochizuki",
        "Lord Moritoki", "...a ninja", "Queen of Sheba", "Tomoe Gozen",
        "Scheherazade", "Penthesilea", "Wu Zetian", "Yan Qing",
        "Columbus", "Moriarty", "Chiyome", "Tomoe",
    )
    _vn_dash_line_re = _re.compile(r"(^|\n)[―—–\-]+")
    _vn_translation_map = None
    _vn_translation_map_by_war = None
    _vn_translation_sig = None
    _vn_ru_war_cache = {}

    # Built-in RU war ids, baked in at build time (game/translations/,
    # 97 files). A static set, not a file check: on Android the loader's
    # file list can be incomplete when the war list first renders, and a
    # badge built off file existence then stays hidden even though the
    # translation is there and the map loads it. Regenerate when new RU
    # files ship (source: translation_full/ru/).
    _VN_RU_WAR_IDS = frozenset({
        "100", "101", "102", "103", "104", "105", "106", "107", "108",
        "201", "202", "203", "204",
        "300", "301", "302", "303", "304", "305", "306", "307", "308",
        "309", "310", "311",
        "400", "401", "402", "403", "404", "405", "407", "500", "501",
        "1001", "1002", "1003", "1004", "1006",
        "8088", "8090", "8091", "8092", "8093", "8094", "8095", "8096",
        "8098", "8099", "8100", "8101", "8102", "8103", "8109", "8113",
        "8123", "8156", "8161", "8183", "8188", "8196", "8200", "8208",
        "8225", "8230", "8238", "8240", "8273", "8290", "8308", "8313",
        "8335", "8346", "8347", "8348", "8350", "8351", "8352", "8353",
        "8354", "8355", "8356", "8357", "8358", "8359", "8360", "8361",
        "8362", "8364", "8365", "8366", "8367", "8368", "8369", "8370",
        "11000", "12000", "13000", "14000",
    })

    # Speaker names, EN (as the scripts write them) -> RU (as the dialogue
    # name plate shows them). The reader translates the name at display
    # time only (vn_translate_speaker); the original name still drives the
    # talk highlight / slot matching, which compares against the English
    # chara definitions. Names not in the map are shown as-is. Source:
    # translation_story_v2/refs/speaker_names_ru.json (final 18.12.2026,
    # 673 entries). Regenerate when the name map grows.
    _VN_SPEAKER_NAMES_RU = {
        '???': '???',
        'A.I.': 'ИИ',
        'Abe no Seimei': 'Абэ-но Сэймэй',
        'Abigail': 'Эбигейл',
        'Abigail Williams': 'Эбигейл Уильямс',
        'Achilles': 'Ахиллес',
        'Adele': 'Адель',
        'Aesc': 'Тонелико',
        'Agravain': 'Агравейн',
        'Ajai': 'Аджай',
        'Akanesawa': 'Аканэдзава',
        'Akechi Mitsuhide': 'Акэти Мицухидэ',
        'Akuta Hinako': 'Акута Хинако',
        'Albion': 'Альбион',
        'Alexander': 'Александр',
        'Alien God': 'Чужой Бог',
        'All': 'Все',
        'Altera': 'Альтера',
        'Altera Santa': 'Альтера Санта',
        'Altria': 'Артурия',
        'Altria Alter': 'Артурия Альтер',
        'Altria Caster': 'Артурия Кастер',
        'Altria Pendragon': 'Артурия Пендрагон',
        'Amadeus': 'Амадей',
        'Amakusa Shirou': 'Амакуса Широ',
        'Amatsuka-senpai': 'Амацука-сэнпай',
        'Amazones CEO': 'Гендиректор „Амазонес“',
        'Ana': 'Ана',
        'Anastasia': 'Анастасия',
        'Anastasia Nikolaevna Romanova': 'Анастасия Николаевна Романова',
        'Andersen': 'Андерсен',
        'Andromeda': 'Андромеда',
        'Angra Mainyu': 'Ангра Майнью',
        'Animusphere Family': 'Семья Анимусфир',
        'Anki Ereshkigal': 'Анки-Эрешкигаль',
        'Anne': 'Энн',
        'Anning': 'Эннинг',
        'Anthony': 'Энтони',
        'Antonio Salieri': 'Антонио Сальери',
        'Aozaki Aoko': 'Аозаки Аоко',
        'Aphrodite': 'Афродита',
        'Apollo': 'Аполлон',
        'Apostles of the Alien World': 'Апостолы Чужого Мира',
        'Arash': 'Араш',
        'Archer of Shinjuku': 'Арчер Синдзюку',
        'Archetype: EARTH': 'Архетип: Земля',
        'Archetype: Earth': 'Архетип: Земля',
        'Arcueid Brunestud': 'Арквейд Брюнстад',
        'Arjuna': 'Арджуна',
        'Arjuna Alter': 'Арджуна Альтер',
        'Arnold': 'Арнольд',
        'Artemis': 'Артемида',
        'Arthur Pendragon': 'Артур Пендрагон',
        'Artoria Alter': 'Артурия Альтер',
        'Artoria Avalon': 'Артурия Авалон',
        'Artoria Caster': 'Артурия Кастер',
        'Artoria Pendragon': 'Артурия Пендрагон',
        'Asagami Fujino': 'Асагами Фуджино',
        'Asclepius': 'Асклепий',
        'Asha': 'Аша',
        'Ashiya Douman': 'Асия Доуман',
        'Ashtart': 'Аштарт',
        'Ashtart Origin': 'Аштарт Ориджин',
        'Ashwatthama': 'Ашваттхама',
        'Assassin of Paraíso': 'Ассасин Параисо',
        'Assassin of Shinjuku': 'Ассасин Синдзюку',
        'Assassin-Class': 'Класс Ассасин',
        'Asterios': 'Астериос',
        'Astolfo': 'Астольфо',
        'Astraea': 'Астрея',
        'Atalante': 'Аталанта',
        'Atalante Alter': 'Аталанта Альтер',
        'Aurora': 'Аврора',
        'Avenger': 'Авенджер',
        'Avicebron': 'Авицеброн',
        'Aśvatthāman': 'Ашваттхама',
        'BB': 'БиБи',
        'BB Cosmo': 'БиБи Космо',
        'BB Dubai': 'БиБи Дубай',
        'BB Lily': 'БиБи Лили',
        'BB/GO': 'БиБи/GO',
        'Babbage': 'Бэббидж',
        'Baobhan Sith': 'Баован Ши',
        'Barghest': 'Баргест',
        'Bartholomew': 'Бартоломью',
        'Bazett': 'Базетт',
        'Bedivere': 'Бедивер',
        'Beni-Enma': 'Бэни-Энма',
        'Benkei': 'Бэнкэй',
        'Beowulf': 'Беовульф',
        'Berserker of Saṃghāta Hell': 'Берсеркер Ада Самгхата',
        'Beryl': 'Берил',
        'Beryl Gut': 'Берил Гат',
        'Bhima': 'Бхима',
        'Bhīma': 'Бхима',
        'Billy': 'Билли',
        'Blackbeard': 'Чёрная Борода',
        'Blavatsky': 'Блаватская',
        'Boar Piglet': 'Кабанчик',
        'Boggart': 'Боггарт',
        'Both': 'Оба',
        'Boudica': 'Боудика',
        'Boy': 'Мальчик',
        'Bradamante': 'Брадаманта',
        'Britomart': 'Бритомарта',
        'Brynhild': 'Брюнхильда',
        'Brynhildr': 'Брюнхильда',
        'Bunyan': 'Баньян',
        'Busy Author': 'Занятый автор',
        'Caenis': 'Кенида',
        'Caesar': 'Цезарь',
        'Cagliostro': 'Калиостро',
        'Caligula': 'Калигула',
        'Camazotz': 'Камазотц',
        'Captain': 'Капитан',
        'Caren': 'Карэн',
        'Carmilla': 'Кармилла',
        'Carter': 'Картер',
        'Caster': 'Кастер',
        'Caster of Limbo': 'Кастер Лимбо',
        'Caster of Storytelling': 'Кастер-сказительница',
        'Castoria': 'Кастория',
        'Cath Palug': 'Кат Палуг',
        'Cerejeira': 'Сережейра',
        'Chacha': 'Чача',
        'Chairman Yoshida': 'Председатель Ёсида',
        'Chaldea Staff': 'Сотрудники Халдеи',
        'Charlemagne': 'Шарлемань',
        'Charlotte Corday': 'Шарлотта Корде',
        'Chen Gong': 'Чэнь Гун',
        'Chief Retainer Mash': 'Главный вассал Машу',
        'Chinatsu': 'Тинацу',
        'Chiron': 'Хирон',
        'Chloe': 'Хлоя',
        'Chris': 'Крис',
        'Ciel': 'Сиэль',
        'Circe': 'Цирцея',
        'Cleopatra': 'Клеопатра',
        'Cnoc na Riabh': 'Кнок-на-Риав',
        'Columbus': 'Колумб',
        'Con': 'Кон',
        'Constantine XI': 'Константин XI',
        'Count Peperon': 'Граф Пеперон',
        'Count of Monte Cristo': 'Граф Монте-Кристо',
        'Crimson Codex': 'Багровый кодекс',
        'Crypters': 'Криптеры',
        'Cu Chulainn': 'Кухулин',
        'Cu Chulainn Alter': 'Кухулин Альтер',
        'Cursed Arm': 'Проклятая Рука',
        'Cyrano': 'Сирано',
        'Cú Chulainn': 'Кухулин',
        'Cú Chulainn Alter': 'Кухулин Альтер',
        'DOUMAN': 'ДОУМАН',
        'Da Vinci': 'Да Винчи',
        'Da Vinci-chan': 'Да Винчи-тян',
        'Dahut': 'Дахут',
        'Daikokuten': 'Дайкокутэн',
        'Dante Alighieri': 'Данте Алигьери',
        'Danzo': 'Дандзо',
        'David': 'Давид',
        'David Bluebook': 'Дэвид Блюбук',
        'Daybit': 'Дейбит',
        'Daybit Sem Void': 'Дейбит Сэм Войд',
        'Demeter': 'Деметра',
        'Demon King Nobunaga': 'Король Демонов Нобунага',
        'Diarmuid': 'Диармайд',
        'Dioscuri': 'Диоскуры',
        'Dioscuri - Castor': 'Диоскуры — Кастор',
        'Dioscuri - Pollux': 'Диоскуры — Поллукс',
        'Don Quixote': 'Дон Кихот',
        'Dr. Roman': 'Доктор Роман',
        'Draco': 'Драко',
        'Drake': 'Дрейк',
        'Dumuzid': 'Думузи',
        'Durga': 'Дурга',
        'Duryodhana': 'Дурьодхана',
        'Dust of Osiris': 'Прах Осириса',
        'Duston': 'Дастон',
        'EMIYA': 'ЭМИЯ',
        'Edison': 'Эдисон',
        'Edison Alter': 'Эдисон Альтер',
        'Edmond Dantes': 'Эдмон Дантес',
        'Edmond Dantès': 'Эдмон Дантес',
        'El-Melloi II': 'Эль-Меллой II',
        'Elisa the Nine-Tattooed Dragon': 'Элиза, Дракон с девятью татуировками',
        'Elisabeth': 'Элизабет',
        'Elron': 'Элрон',
        'Emiya': 'Эмия',
        'Emiya Alter': 'Эмия Альтер',
        'Enkidu': 'Энкиду',
        'Ereshkigal': 'Эрешкигаль',
        'Erice': 'Эрисэ',
        'Europa': 'Европа',
        'Euryale': 'Эвриала',
        'Evil Dragon': 'Злой дракон',
        'Fairy Knight Gawain': 'Рыцарь Фей Гавейн',
        'Fairy Knight Lancelot': 'Рыцарь Фей Ланселот',
        'Fairy Knight Tristan': 'Рыцарь Фей Тристан',
        'Faker': 'Фейкер',
        'Fergus': 'Фергус',
        'Fionn': 'Финн',
        'Fionn mac Cumhaill': 'Финн мак Кумал',
        'First Hassan': 'Первый Хассан',
        'First Lady': 'Первая леди',
        'Foreign God': 'Чужой Бог',
        'Foreign Priestess': 'Жрица Чужого Бога',
        'Fou': 'Фоу',
        'Fran': 'Фран',
        'Fujimaru Ritsuka': 'Фуджимару Рицука',
        'Fujiwara-no-Kaoruko': 'Фудзивара-но-Каоруко',
        'Fuuma Kotarou': 'Фума Котаро',
        'Galahad': 'Галахад',
        'Galatea': 'Галатея',
        'Ganesha': 'Ганеша',
        'Gareth': 'Гарет',
        'Gawain': 'Гавейн',
        'General Setsubun': 'Генерал Сэцубун',
        'Georgios': 'Георгий',
        'Gerda': 'Герда',
        'Geronimo': 'Джеронимо',
        'Gilgamesh': 'Гильгамеш',
        'Gilles': 'Жиль',
        'Girl': 'Девочка',
        'God Arjuna': 'Бог Арджуна',
        'Goddess Columbia': 'Богиня Колумбия',
        'Goddess Rhongomyniad': 'Богиня Ронгоминиад',
        'Goetia': 'Гоэтия',
        'Golden BB': 'Золотая БиБи',
        'Goredolf': 'Гордольф',
        'Goredolf Musik': 'Гордольф Музик',
        'Gorgeous P': 'Великолепный Пи',
        'Gorgon': 'Горгона',
        'Gray': 'Грей',
        'Great Oni': 'Великий они',
        'Grigori Rasputin': 'Григорий Распутин',
        'Grímr the Sage': 'Мудрец Гримр',
        'Gudako': 'Гудако',
        'Gudao': 'Гудао',
        'Habetrot': 'Хабетрот',
        'Han Xin': 'Хань Синь',
        'Hasara': 'Хасара',
        'Hassan': 'Хассан',
        'Hassan of the Cursed Arm': 'Хассан Проклятой Руки',
        'Hassan of the Hundred Personas': 'Столикий Хассан',
        'Hassan of the Serenity': 'Хассан Безмятежности',
        'Hassan of the Shining Star': 'Хассан Сверкающей Звезды',
        'Hattori Takeo': 'Хаттори Такэо',
        'Hektor': 'Гектор',
        'Helena': 'Елена',
        'Hephaestion': 'Гефестион',
        'Hephaestus': 'Гефест',
        'Heracles': 'Геракл',
        'Heroine XX': 'Героиня XX',
        'Hibino Hibiki': 'Хибино Хибики',
        'Higekuro': 'Хигэкуро',
        'High Priest of Makuzu': 'Верховный жрец Макудзу',
        'Hijikata': 'Хиджиката',
        'Hijikata Toshizo': 'Хиджиката Тошизо',
        'Hildr': 'Хильдр',
        'Himiko': 'Химико',
        'Holmes': 'Холмс',
        'Hopkins': 'Хопкинс',
        'Hotaru': 'Хотару',
        'Huang Feihu': 'Хуан Фэйху',
        'Hundred Personas': 'Сто Лиц',
        'Huyan Zhuo': 'Хуянь Чжо',
        'Ibaraki-Douji': 'Ибараки-Додзи',
        'Ibaraki-douji': 'Ибараки-додзи',
        'Ibuki-Douji': 'Ибуки-Додзи',
        'Ibuki-douji': 'Ибуки-додзи',
        'Illya': 'Иллия',
        'Infantrywoman Nobbu': 'Ноббу-пехотинец',
        'Inshun': 'Инсюн',
        'Ishida Mitsunari': 'Исида Мицунари',
        'Ishtar': 'Иштар',
        'Ishtar Commentary': 'Комментарий Иштар',
        'Iskandar': 'Искандар',
        'Itou Kashitarou': 'Ито Каситаро',
        'Ivan the Terrible': 'Иван Грозный',
        'Iyo': 'Иё',
        'Izcalli': 'Искалли',
        'Izo': 'Идзо',
        'Izumo-no-Okuni': 'Идзумо-но-Окуни',
        'Jack': 'Джек',
        'Jacques de Molay': 'Жак де Моле',
        'Jaguar Warrior': 'Воин-ягуар',
        'Jalter': 'Жальтер',
        'James Moriarty': 'Джеймс Мориарти',
        'Jane': 'Джейн',
        'Jason': 'Ясон',
        'Jeanne': 'Жанна',
        'Jeanne Alter': 'Жанна Альтер',
        'Jeanne Alter Santa Lily': 'Жанна Альтер Санта Лили',
        "Jeanne d'Arc": "Жанна д'Арк",
        "Jeanne d'Arc Alter": "Жанна д'Арк Альтер",
        "Jeanne d'Arc Alter Santa Lily": "Жанна д'Арк Альтер Санта Лили",
        'Jekyll': 'Джекилл',
        'Jinako': 'Дзинако',
        'Jing Ke': 'Цзин Кэ',
        'Jingle Abel Meuniere': 'Джингл Абель Мёнье',
        'Juliet': 'Джульетта',
        'Kadoc': 'Кадок',
        'Kadoc Zemlupus': 'Кадок Землупус',
        'Kali': 'Кали',
        'Kama': 'Кама',
        'Karl der Grosse': 'Карл Великий',
        'Karna': 'Карна',
        'Kasuga-no-Tsubone': 'Касуга-но-Цубонэ',
        'Katsuragi Chikagi': 'Кацураги Тикаги',
        'Katsushika Hokusai': 'Кацусика Хокусай',
        'Kawai': 'Каваи',
        'Kazuradrop': 'Кадзурадроп',
        'Kid Gil': 'Малыш Гил',
        'Kiichi Hogen': 'Киити Хогэн',
        'King Hassan': 'Король Хассан',
        'King of Dinosaurs': 'Король динозавров',
        'Kingprotea': 'Кингпротея',
        'Kingprotea Alter': 'Кингпротея Альтер',
        'Kingu': 'Кингу',
        'Kinomi Housuke': 'Киноми Хосукэ',
        'Kirschtaria': 'Кирштария',
        'Kirschtaria Wodime': 'Кирштария Водайм',
        'Kishinami Hakuno': 'Кисинами Хакуно',
        'Kiyohime': 'Киёхимэ',
        'Kojirou': 'Коджиро',
        'Komahime': 'Комахимэ',
        'Kotomine Kirei': 'Котомине Кирей',
        'Koyanskaya': 'Коянская',
        'Koyanskaya of Darkness': 'Коянская Тьмы',
        'Koyanskaya of Light': 'Коянская Света',
        'Kriemhild': 'Кримхильда',
        'Kukochihiko': 'Кукотихико',
        'Kukulcan': 'Кукулькан',
        'Kukulkan': 'Кукулькан',
        'Kumanoin Yoshisuke': 'Куманоин Ёсисукэ',
        'Kuonji Alice': 'Куондзи Алиса',
        'Kyokutei Bakin': 'Кёкутэй Бакин',
        'Kyrie': 'Кирие',
        'Kōnstantînos XI': 'Константин XI',
        'Lady Avalon': 'Леди Авалон',
        'Lainur': 'Лайнур',
        'Lakshmi': 'Лакшми',
        'Lambda': 'Лямбда',
        'Lancelot': 'Ланселот',
        'Lanling Wang': 'Принц Ланьлин',
        'Lavinia': 'Лавиния',
        'Leonardo da Vinci': 'Леонардо да Винчи',
        'Leonidas': 'Леонид',
        'Lev': 'Лев',
        'Lev Goetia': 'Лев Гоэтия',
        'Lev Lainur Flauros': 'Лев Лайнур Флаурос',
        'Li Shuwen': 'Ли Шувэнь',
        'Lilith': 'Лилит',
        'Lily': 'Лили',
        'Limbo': 'Лимбо',
        'Lion King': 'Король-Лев',
        'Locusta': 'Локуста',
        'Lord Logres': 'Лорд Логрес',
        'Mable': 'Мэйбл',
        'Macarios': 'Макариос',
        'Madam Cosmotic Beauty': 'Мадам Космотическая Красота',
        'Magifender Girl': 'Девочка-магифендер',
        'Makiri': 'Макири',
        'Man': 'Мужчина',
        'Man-Slayer Shinbei': 'Синбэй-убийца',
        'Manannan': 'Мананнан',
        'Mandricardo': 'Мандрикардо',
        'Mara': 'Мара',
        'Marie': 'Мария',
        'Marie (Alter)': 'Мария Альтер',
        'Marie Antoinette': 'Мария Антуанетта',
        'Maris Chaldeas': 'Марис Халдеас',
        'Marisbury': 'Марисбили',
        'Marisbury Animusphere': 'Марисбили Анимусфир',
        'Martha': 'Марта',
        'Mary': 'Мэри',
        'Mash': 'Машу',
        'Mash (Narrator)': 'Машу (рассказчица)',
        'Mash Kyrielight': 'Машу Кириелайт',
        'Mata Hari': 'Мата Хари',
        'Matsudaira Nobutsuna': 'Мацудайра Нобуцуна',
        'Mausoleum of Azrael': 'Мавзолей Азраила',
        'Mecha Eli-chan': 'Меха-Эли-тян',
        'Medb': 'Медб',
        'Medea': 'Медея',
        'Medea Lily': 'Медея Лили',
        'Medusa': 'Медуза',
        'Megalos': 'Мегалос',
        'Meltryllis': 'Мелтлиллис',
        'Melusine': 'Мелюзина',
        'Mephisto': 'Мефисто',
        'Mephistopheles': 'Мефистофель',
        'Merlin': 'Мерлин',
        'Metatron Jeanne': 'Метатрон Жанна',
        'Meunière': 'Мёнье',
        'Minamoto no Raikou': 'Минамото-но Райко',
        'Minamoto no Tametomo': 'Минамото-но Тамэтомо',
        'Minamoto no Yoshitsune': 'Минамото-но Ёсицунэ',
        'Minamoto-no-Raikou': 'Минамото-но-Райко',
        'Minamoto-no-Tametomo': 'Минамото-но Тамэтомо',
        'Miss Boot Line': 'Мисс Бут Лайн',
        'Miss Crane': 'Мисс Крейн',
        'Mister Sheep': 'Мистер Овечка',
        'Miyamoto Iori': 'Миямото Иори',
        'Miyamoto Musashi': 'Миямото Мусаши',
        'Miyu': 'Мию',
        'Mk. II': 'Мк. II',
        'Mnemosyne': 'Мнемосина',
        'Mochizuki Chiyome': 'Мотидзуки Тиёмэ',
        'Molay': 'Моле',
        'Monte Cristo': 'Монте-Кристо',
        'Monte Cristo (Id)': 'Монте-Кристо (Ид)',
        'Mordred': 'Мордред',
        'Morgan': 'Моргана',
        'Morgan le Fay': 'Моргана ле Фей',
        'Mori Nagayoshi': 'Мори Нагаёси',
        'Moriarty': 'Мориарти',
        'Murasaki Shikibu': 'Мурасаки Сикибу',
        'Murian': 'Муриан',
        'Musashi': 'Мусаши',
        'Museum Curator': 'Куратор музея',
        'Myourenji Arou': 'Мёрэндзи Ароу',
        'Mysterious Alter Ego Lambda': 'Таинственная Альтер Эго Лямбда',
        'Mysterious Executor C.I.E.L': 'Таинственный Экзекутор Сиэль',
        'Mysterious Heroine X': 'Таинственная Героиня Икс',
        'Mysterious Heroine X Alter': 'Таинственная Героиня Икс Альтер',
        'Mysterious Heroine XX': 'Таинственная Героиня XX',
        'Mysterious Heroine XX Alter': 'Таинственная Героиня XX Альтер',
        'Mysterious Racer X': 'Таинственная гонщица Икс',
        'Nagakura Shinpachi': 'Нагакура Синпати',
        'Nagao Kagetora': 'Нагао Кагэтора',
        'Nagiko': 'Нагико',
        'Nameless Master': 'Безымянный Мастер',
        'Nameless Tortoise': 'Безымянная черепаха',
        'Napoleon': 'Наполеон',
        'Nemo': 'Немо',
        'Nemo Baker': 'Немо Пекарь',
        'Nemo Bakery': 'Немо Пекарь',
        'Nemo Engine': 'Немо Механик',
        'Nemo Engineer': 'Немо Механик',
        'Nemo Marine': 'Немо Моряк',
        'Nemo Nurse': 'Немо Медсестра',
        'Nemo Professor': 'Немо Профессор',
        'Nemo Santa': 'Немо Санта',
        'Nero': 'Нерон',
        'Nero Bride': 'Нерон Невеста',
        'Nezha': 'Нэчжа',
        'Nightingale': 'Найтингейл',
        'Nightingale Santa': 'Найтингейл Санта',
        'Nikitich': 'Никитич',
        "Nikitich (Koyanskaya's Guardian)": 'Добрыня Никитич (Защитник Коянской)',
        'Nikola Tesla': 'Никола Тесла',
        'Nite-Brite': 'Найт-Брайт',
        'Nitocris': 'Нитокрис',
        'Nitocris Alter': 'Нитокрис Альтер',
        'Nobbu': 'Ноббу',
        'Nobukatsu': 'Нобукацу',
        'Nobunaga': 'Нобунага',
        'Nursery Rhyme': 'Нёрсери Райм',
        'Oberon': 'Оберон',
        'Oberon Vortigern': 'Оберон Вортигерн',
        'Octavia': 'Октавия',
        'Oda Kippoushi': 'Ода Киппоуси',
        'Oda Nobukatsu': 'Ода Нобукацу',
        'Oda Nobunaga': 'Ода Нобунага',
        'Odysseus': 'Одиссей',
        'Okada Izo': 'Окада Идзо',
        'Okita': 'Окита',
        'Okita Alter': 'Окита Альтер',
        'Okita J. Souji': 'Окита Дж. Содзи',
        'Okita Souji': 'Окита Содзи',
        'Okita Souji Alter': 'Окита Содзи Альтер',
        'Old Man of the Mountain': 'Старец Горы',
        'Olga Marie': 'Ольга-Мария',
        'Olga Marie Animusphere': 'Ольга-Мария Анимусфир',
        'Onui': 'Онуи',
        'Ophelia': 'Офелия',
        'Ophelia Phamrsolone': 'Офелия Фамрсолон',
        'Orion': 'Орион',
        'Ortlinde': 'Ортлинда',
        'Oryou': 'Орё',
        'Osakabehime': 'Осакабэхимэ',
        'Otohime Kiyohime': 'Отохимэ Киёхимэ',
        'Otora': 'Отора',
        'Ouban Ashiya Douman': 'Оубан Асия Доуман',
        'Ozymandias': 'Озимандиас',
        'P.A. System': 'Громкоговоритель',
        'Paracelsus': 'Парацельс',
        'Paris': 'Парис',
        'Parvati': 'Парвати',
        'Passionlip': 'Пэшнлип',
        'Patxi': 'Патси',
        'Penthesilea': 'Пентесилея',
        'Peperoncino': 'Пеперончино',
        'Percival': 'Персиваль',
        'Phantom': 'Фантом',
        'Pope Johanna': 'Папесса Иоанна',
        'Prakash': 'Пракаш',
        'Priest': 'Священник',
        'Priest Vucub': 'Жрец Вукуб',
        'Primate Murder': 'Убийца Приматов',
        'Prince of Lan Ling': 'Принц Ланьлин',
        'Professor M': 'Профессор М',
        'Prometheus-Hephaestus': 'Прометей-Гефест',
        'Proto Arthur': 'Прото-Артур',
        'Prototype Merlin': 'Прото-Мерлин',
        'Ptolemaios': 'Птолемей',
        'Ptolemaîos': 'Птолемей',
        'Pārvatī': 'Парвати',
        'Qin Liangyu': 'Цинь Лянъюй',
        'Qin Shi Huang': 'Цинь Шихуанди',
        'Queen of Sheba': 'Царица Савская',
        'Quetzalcoatl': 'Кетцалькоатль',
        'Rama': 'Рама',
        'Rani-XII': 'Рани-XII',
        'Ranmaru X': 'Ранмару Икс',
        'Rasputin': 'Распутин',
        'Record Keeper': 'Хранитель записей',
        'Red Hare': 'Красный Заяц',
        'Redra Bit': 'Редра Бит',
        'Reines': 'Рейнес',
        'Rengoku': 'Рэнгоку',
        'Rider': 'Райдер',
        'Rider of Kālasūtra Hell': 'Райдер Ада Каласутра',
        'Rider-Class': 'Класс Райдер',
        'Robin Hood': 'Робин Гуд',
        'Roland': 'Роланд',
        'Romani Archaman': 'Романи Архиман',
        'Romulus': 'Ромул',
        'Romulus-Quirinus': 'Ромул-Квирин',
        'Romulus=Quirinus': 'Ромул-Квирин',
        'Ruby': 'Руби',
        'Ryougi Shiki': 'Рёги Шики',
        'Ryouma': 'Рёма',
        'Saber': 'Сэйбер',
        'Saber-Class': 'Класс Сэйбер',
        'Saito Hajime': 'Сайто Хаджимэ',
        'Sakamoto Ryouma': 'Сакамото Рёма',
        'Sakata Kintoki': 'Саката Кинтоки',
        'Sakura': 'Сакура',
        'Salieri': 'Сальери',
        'Salome': 'Саломея',
        'Sancho': 'Санчо',
        'Sanson': 'Сансон',
        'Santa Alter': 'Санта-Альтер',
        'Santa Island Mask': 'Маска острова Санта',
        'Santa Karna': 'Санта Карна',
        'Santa Martha': 'Санта Марта',
        'Sanzang': 'Саньцзан',
        'Sasaki Kojirou': 'Сасаки Коджиро',
        'Scandinavia Peperoncino': 'Скандинавия Пеперончино',
        'Scathach': 'Скатах',
        'Scathach-Skadi': 'Скатах-Скади',
        'Scheherazade': 'Шахерезада',
        'Scáthach': 'Скатах',
        'Scáthach-Skadi': 'Скатах-Скади',
        'Sefar': 'Сефар',
        'Sei Shounagon': 'Сэй Сёнагон',
        'Semiramis': 'Семирамида',
        'Sen-no-Rikyu': 'Сэн-но-Рикю',
        'Senji Muramasa': 'Сэндзи Мурамаса',
        'Serenity': 'Серенити',
        'Serizawa Kamo': 'Сэридзава Камо',
        'Sessyoin Kiara': 'Сэссёин Киара',
        'Sessyoin Lily': 'Сэссёин Лили',
        'Sha Wujing': 'Ша Уцзин',
        'Shakespeare': 'Шекспир',
        'Sherlock Holmes': 'Шерлок Холмс',
        'Shiva': 'Шива',
        'Shizuki Soujuurou': 'Сидзуки Содзюро',
        'Shuten-Douji': 'Сютэн-Додзи',
        'Shuten-douji': 'Сютэн-додзи',
        'Siduri': 'Сидури',
        'Sieg': 'Зиг',
        'Siegfried': 'Зигфрид',
        'Sigurd': 'Сигурд',
        'Sion': 'Сион',
        'Sion Eltnam Sokaris': 'Сион Эльтнем Сокарис',
        'Sirius Light': 'Свет Сириуса',
        'Sita': 'Сита',
        'Sitonai': 'Ситонай',
        'Sizuki Soujyuro': 'Сидзуки Содзюро',
        'Soldier': 'Солдат',
        'Solomon': 'Соломон',
        'Space Ereshkigal': 'Космическая Эрешкигаль',
        'Space Ishtar': 'Космическая Иштар',
        'Sparrow': 'Воробей',
        'Spartacus': 'Спартак',
        'Spriggan': 'Спригган',
        'Stheno': 'Сфено',
        'Subject E': 'Образец Е',
        'Sugitani Zenjubou': 'Сугитани Дзэндзюбо',
        'Summer Lion King': 'Летний Король-Лев',
        'Super Bunyan': 'Супер Баньян',
        'Super Orion': 'Супер Орион',
        'Surtr': 'Сурт',
        'Suzuka Gozen': 'Судзука Годзэн',
        'Sylvia': 'Сильвия',
        'Sétanta': 'Сетанта',
        'Taigong Wang': 'Тайгун Ван',
        'Taira no Kagekiyo': 'Тайра-но Кагэкиё',
        'Taira-no-Kagekiyo': 'Тайра-но-Кагэкиё',
        'Takasugi': 'Такасуги',
        'Takasugi Shinsaku': 'Такасуги Синсаку',
        'Takechi Zuizan': 'Такэти Дзуйдзан',
        'Takeda Harunobu': 'Такэда Харунобу',
        'Tam Lin Gawain': 'Там Лин Гавейн',
        'Tam Lin Lancelot': 'Там Лин Ланселот',
        'Tam Lin Tristan': 'Там Лин Тристан',
        'Tamamo Cat': 'Тамамо Кэт',
        'Tamamo Vitch Koyanskaya': 'Тамамо Вич Коянская',
        'Tamamo-no-Mae': 'Тамамо-но-Маэ',
        'Tawara Touta': 'Тавара Тоута',
        'Tell': 'Телль',
        'Tenochtitlan': 'Теночтитлан',
        'Tenochtitlan Bunny': 'Теночтитлан Банни',
        'Tepeu': 'Тепеу',
        'Tezcatlipoca': 'Тескатлипока',
        'The Chaldean': 'Халдеец',
        'The Count': 'Граф',
        'Thomas Edison Alter': 'Томас Эдисон Альтер',
        'Thrúd': 'Труд',
        'Tiamat': 'Тиамат',
        'Tlaloc': 'Тлалок',
        'Tomoe Gozen': 'Томоэ Годзэн',
        'Tonelico': 'Тонелико',
        'Trismegistus Staff': 'Персонал Трисмегистуса',
        'Tristan': 'Тристан',
        'Trưng Nhị': 'Чынг Ни',
        'Trưng Trắc': 'Чынг Чак',
        'Tsukiji Tobimaru': 'Цукидзи Тобимару',
        'Tutankhamun': 'Тутанхамон',
        'U-Olga Marie': 'U-Ольга Мария',
        'Umisachihiko': 'Умисатихико',
        'Ushi Gozen': 'Уши Годзэн',
        'Ushiwakamaru': 'Ушивакамару',
        'Valkyrie': 'Валькирия',
        'Van Gogh': 'Ван Гог',
        'Villager': 'Житель',
        'Violet': 'Вайолет',
        'Vlad III': 'Влад III',
        'Voice': 'Голос',
        'Voyager': 'Вояджер',
        'Vritra': 'Вритра',
        'Wandjina': 'Ванджина',
        'Warden Medb': 'Надзирательница Медб',
        'Warrior of Darkness Munenori': 'Воин тьмы Мунэнори',
        'Watanabe-no-Tsuna': 'Ватанабэ-но-Цуна',
        'Woodwose': 'Вудвуз',
        'Wu Zetian': 'У Цзэтянь',
        'Wǔ': 'У',
        'X': 'Икс',
        'X Alter': 'Икс Альтер',
        'XX Alter': 'XX Альтер',
        'Xiang Yu': 'Сян Юй',
        'Xquic': 'Ишкик',
        'Xu Fu': 'Сюй Фу',
        'Yagyu Tajima-no-kami': 'Ягю Тадзима-но-ками',
        'Yamanami Keisuke': 'Яманами Кэйсукэ',
        'Yamato Takeru': 'Ямато Такэру',
        'Yan Qing': 'Янь Цин',
        'Yang Guifei': 'Ян Гуйфэй',
        'Yaraändoo': 'Яраанду',
        'Yu Mei-ren': 'Красавица Юй',
        'Yui Shousetsu': 'Юи Сёсэцу',
        'Zenobia': 'Зенобия',
        'Zeus': 'Зевс',
        'Zhang Jue': 'Чжан Цзюэ',
        'Zhu Bajie': 'Чжу Бацзе',
        'Ziusu-dra': 'Зиусудра',
        '[servantName 602900:Assassin of Paraíso:Mochizuki Chiyome]': 'Мотидзуки Тиёмэ',
        "d'Eon": "д'Эон",
        'Āyus': 'Аюс',
    }

    def vn_translate_speaker(name):
        """Russian speaker name for the dialogue name plate / backlog, or
        the original name when there is no mapping (or the RU override is
        off). Only the display name is translated -- the original still
        drives talk highlight and slot matching (see vn_show_message).
        Colour tags are stripped before lookup."""
        if not name:
            return name or ""
        if not renpy.store.vn_ru_enabled:
            return _vn_strip_tags(name)
        clean = _vn_strip_tags(name).strip()
        return _VN_SPEAKER_NAMES_RU.get(clean, clean)

    def _vn_translation_signature():
        """Fingerprint of every file the translation map is built from:
        (path, mtime, size) for the RU files and the source texts. When
        the user edits a translation while the game runs, the fingerprint
        changes and vn_translation_map() rebuilds instead of serving the
        stale session map. Cheap: a handful of os.stat calls."""
        import os
        sig = []
        def _stat(p):
            try:
                if p and os.path.isfile(p):
                    st = os.stat(p)
                    sig.append((p, st.st_mtime, st.st_size))
            except Exception:
                pass
        try:
            _stat(os.path.join(renpy.config.gamedir, "texts_ru.json"))
            _stat(os.path.join(renpy.config.gamedir, "texts_ru_fuyuki.json"))
            for fname in ("texts_en_all.json", "texts_jp_only.json"):
                _stat(os.path.join(renpy.config.gamedir, fname))
            for trans_dir in (os.path.join(renpy.config.gamedir, "translations"),
                              _vn_android_translations_dir()):
                if not trans_dir:
                    continue
                try:
                    for name in sorted(os.listdir(trans_dir)):
                        if name.lower().endswith(".json"):
                            _stat(os.path.join(trans_dir, name))
                except Exception:
                    pass
        except Exception:
            pass
        return tuple(sig)

    def _vn_strip_tags(s):
        # Normalise a line for map lookup. Strip colour tags in both forms:
        # the raw [51d4ff]/[-] from the export files, and the parser's
        # {color=#51d4ff}/{/color} markup that the displayed text carries.
        # Also drop the [line N] dash rule ("―" U+2015, rendered by the
        # parser wherever the command sits -- start, middle or end of a
        # line -- while the export drops it entirely). A trailing or
        # mid-line [line N] otherwise breaks the match, e.g. Orleans L29
        # "I thought[line 2]" renders as "I thought――" but the map key
        # has plain "I thought".
        s = s or ""
        s = _vn_servant_name_re.sub(
            lambda mm: mm.group(1).split(":")[-1].strip(), s)
        s = _vn_color_re.sub("", s)
        s = _vn_tag_re.sub("", s)
        s = s.replace("―", "")
        s = _vn_dash_line_re.sub(lambda mm: mm.group(1), s)
        # The parser substitutes [%N] (Master name) and [&a:b] (gender)
        # in the displayed text, while the map key (from the export) keeps
        # them literally. Normalise them away / to the same form, or no
        # such line ever matches its translation (e.g. Septem L960
        # "Hahaha! Oh c'mon [%1]..." stayed in English: the tag regex
        # above only strips [51d4ff]/[-], not [%1]).
        s = _re.sub(r"\[%\d+\]", "", s)
        try:
            _gidx = 1 if int(renpy.store.vn_player_gender or 0) else 0
        except Exception:
            _gidx = 1
        def _strip_gender(mm):
            _opts = mm.group(1).split(":")
            return _opts[min(_gidx, len(_opts) - 1)]
        s = _re.sub(r"\[&([^]]+)\]", _strip_gender, s)
        # The parser substitutes [%1] with the player's Master name in the
        # displayed text, while the map key (from the export) has [%1]
        # stripped to a gap by the regex above. Remove the Master name
        # here too, or no [%1] line ever matches its translation.
        # Applied to both sides, so it cannot break a line without [%1].
        try:
            _pname = renpy.store.vn_player_name or "Fujimaru"
        except Exception:
            _pname = "Fujimaru"
        if _pname and len(_pname) >= 2:
            s = s.replace(_pname, "")
        return s.strip()

    # English -> Russian for the gender-tag options ([&him:her], [&Mr.:Ms.], ...).
    # The translation files keep the parser's English placeholders, so the
    # picked option must be translated too, or the Russian line shows an
    # English word (108 L1507 "ненавидела her"). Only unambiguous words are
    # mapped; anything else (names, whole phrases, already-Russian options)
    # passes through unchanged.
    _VN_GENDER_EN_RU = {
        "he": "он", "she": "она", "He": "Он", "She": "Она",
        "him": "его", "her": "её", "Him": "Его", "Her": "Её",
        "his": "его", "His": "Его", "hers": "её", "Hers": "Её",
        "he's": "он", "she's": "она", "He's": "Он", "She's": "Она",
        "he'd": "он бы", "she'd": "она бы", "He'd": "Он бы", "She'd": "Она бы",
        "he'll": "он", "she'll": "она", "He'll": "Он", "She'll": "Она",
        "he've": "он", "she've": "она",
        "himself": "сам", "herself": "сама",
        "himself.": "сам.", "herself.": "сама.",
        "he could": "он мог", "she could": "она могла",
        "he would": "он бы", "she would": "она бы",
        "he doesn't": "он не", "she doesn't": "она не",
        "He always": "Он всегда", "She always": "Она всегда",
        "Mr.": "Г-н", "Ms.": "Г-жа", "Mr": "Г-н", "Ms": "Г-жа",
        "Mister": "Мистер", "Miss": "Мисс",
        "mister": "мистер", "miss": "мисс",
        "Lord": "Лорд", "Lady": "Леди", "lord": "лорд", "lady": "леди",
        "Sir": "Сэр", "sir": "сэр", "ma'am": "мэм",
        "Bro": "Брат", "Sis": "Сестра", "bro": "брат", "sis": "сестра",
        "brother": "брат", "sister": "сестра",
        "brothers": "братья", "sisters": "сёстры",
        "siblings": "братья и сёстры", "family": "семья",
        "son": "сын", "daughter": "дочь",
        "nephew": "племянник", "niece": "племянница",
        "boy": "мальчик", "girl": "девочка", "Boy": "Мальчик", "Girl": "Девочка",
        "man": "мужчина", "woman": "женщина", "Man": "Мужчина", "Woman": "Женщина",
        "guy": "парень", "gal": "девушка", "gals": "девчонки",
        "Guy": "Парень", "Gal": "Девушка",
        "lad": "парень", "lass": "девушка",
        "lad.": "парень.", "girl.": "девочка.",
        "guy's": "парня", "girl's": "девушки", "boy's": "мальчика",
        "man's": "мужчины", "woman's": "женщины",
        "young man": "юноша", "young lady": "юная леди",
        "Young man": "Юноша", "Young lady": "Юная леди",
        "little lady": "юная леди", "Little lady": "Юная леди",
        "Attaboy": "Молодец", "Attagirl": "Умница",
        "bastard": "ублюдок", "bitch": "сука",
        "kid": "ребёнок", "brat": "сопляк",
        "Puppy": "Щенок", "puppy": "щенок",
        "Deerlet": "Оленёнок",
        "wolf cub": "волчонок", "doe": "лань",
        "masculine": "мужской", "feminine": "женский",
        "señor": "сеньор", "señorita": "сеньорита",
        "monsieur": "месье", "mademoiselle": "мадемуазель",
        "pretty princess": "прекрасная принцесса", "Prince Charming": "Прекрасный принц",
        # Japanese options (JP-only wars 405/407/500/501): safety net only,
        # the translation files convert these tags to Russian options or
        # neutral phrasing; anything unmapped would show Japanese literally.
        "彼": "он", "彼女": "она", "彼ら": "они", "彼女たち": "они", "彼女ら": "они",
        "オレ": "я", "わたし": "я", "自分": "я", "こっち": "я",
        "君": "ты", "貴方": "ты", "貴女": "ты", "あなた": "ты",
        "男": "мужчина", "女": "женщина", "少年": "мальчик", "少女": "девочка",
        "男の子": "мальчик", "女の子": "девочка",
        "ミスター": "Мистер", "ミス": "Мисс",
        "くん": "кун", "さん": "сан", "ちゃん": "тян",
    }

    def _vn_to_display_markup(s):
        # A translation file stores colour as [51d4ff]...[-]; the screen
        # only renders Ren'Py {color} markup, so convert on the way out --
        # otherwise the tags show up literally in the dialogue.
        s = _re.sub(r"\[([0-9a-fA-F]{6})\]", r"{color=#\1}", s or "")
        s = s.replace("[-]", "{/color}")
        # The translation keeps the Master-name and gender placeholders
        # ([%1], [&him:her]); the parser substitutes them in the original,
        # so do the same here or the Russian line shows them literally.
        try:
            _pname = renpy.store.vn_player_name or "Fujimaru"
        except Exception:
            _pname = "Fujimaru"
        if _pname:
            s = s.replace("[%1]", _pname)
        try:
            _gidx = 1 if int(renpy.store.vn_player_gender or 0) else 0
        except Exception:
            _gidx = 1
        def _gender_sub(mm):
            _opts = mm.group(1).split(":")
            _picked = _opts[min(_gidx, len(_opts) - 1)]
            # The tag's options are the English words; translate the picked
            # one, or the Russian line shows it literally ("ненавидела her").
            return _VN_GENDER_EN_RU.get(_picked, _picked)
        s = _re.sub(r"\[&([^]]+)\]", _gender_sub, s)
        return s

    def _vn_reapply_dashes(orig, trans):
        # Put the [line N] dash rule back: the export (and the translation)
        # has no dashes, but the displayed block does. Copy the dash run
        # from the start of each original line onto the matching line of
        # the translation, inside its opening colour tag as the parser does.
        # The same applies to a dash run at the END of an original line
        # (108 L1716 "...in the first pl――": the Russian line ended
        # "...в пер" with no dash at all).
        orig_plain = _vn_color_re.sub("", orig or "")
        orig_plain = _vn_tag_re.sub("", orig_plain)
        orig_lines = orig_plain.split("\n")
        out = []
        for i, tline in enumerate((trans or "").split("\n")):
            if i < len(orig_lines):
                dm = _re.match(r"^[―—–\-]+", orig_lines[i])
                if dm:
                    dash = dm.group(0)
                    cm = _re.match(r"(\{color=#[0-9a-fA-F]{6}\})", tline)
                    if cm:
                        tline = tline[:cm.end()] + dash + tline[cm.end():]
                    else:
                        tline = dash + tline
                tm = _re.search(r"[―—–\-]+$", orig_lines[i])
                if tm:
                    tdash = tm.group(0)
                    cm = _re.search(r"\{/color\}$", tline)
                    core = tline[:cm.start()] if cm else tline
                    if not _re.search(r"[―—–\-]$", core):
                        if cm:
                            tline = core + tdash + tline[cm.start():]
                        else:
                            tline = tline + tdash
            out.append(tline)
        return "\n".join(out)

    # Package name of the Android build (android.json). It fixes the
    # user-accessible translations folder:
    #   /sdcard/Android/data/<package>/files/translations/
    _VN_ANDROID_PACKAGE = "ru.fatecustomwars.fgoreader"

    def _vn_android_translations_dir():
        """User-accessible translations folder on Android, or None.

        On Android the built-in game/translations/ lives inside the APK
        (read-only, the user cannot drop files there), so custom
        translations go into the app's external files dir, which the app
        reads without any storage permission. Note: on modern Android
        (11+) the user cannot browse Android/data/ themselves, so files
        get in through the in-game import (vn_android_import.rpy), which
        copies a picked file here. Primary path comes from Android itself
        (Pyjnius getExternalFilesDir); the constructed
        /storage/emulated/0/... path is the fallback when Pyjnius is
        unavailable. Returns None off Android.
        """
        import os
        if "ANDROID_PRIVATE" not in os.environ and "ANDROID_ARGUMENT" not in os.environ:
            # Cheap off-Android check first (ANDROID_PRIVATE is set by the
            # Ren'Py Android bootstrap); the Pyjnius probe below is the
            # real test, this just avoids importing jnius on PC.
            try:
                if not renpy.android:
                    return None
            except Exception:
                return None
        ext = None
        try:
            from jnius import autoclass
            # The activity class is PythonSDLActivity; there is no
            # org.renpy.android.PythonActivity in Ren'Py 8.6.2 RAPT.
            activity = autoclass("org.renpy.android.PythonSDLActivity").mActivity
            f = activity.getExternalFilesDir(None)
            if f is not None:
                ext = f.getAbsolutePath()
        except Exception:
            ext = None
        if not ext:
            # Fallback: the app-specific external dir follows a fixed
            # layout; /storage/emulated/0 is the primary shared storage.
            ext = "/storage/emulated/0/Android/data/%s/files" % _VN_ANDROID_PACKAGE
        d = os.path.join(ext, "translations")
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
        return d if os.path.isdir(d) else None

    def vn_translation_map():
        """{stripped source line: RU line}, from texts_en_all.json +
        texts_jp_only.json (source) and the RU files (translations/).
        {} when no RU file is present. Cached per session, but rebuilt
        when a translation file changes on disk (see
        _vn_translation_signature): editing a translation while the
        game runs is picked up on the next line, no restart needed."""
        global _vn_translation_map, _vn_translation_map_by_war, _vn_translation_sig
        sig = _vn_translation_signature()
        if _vn_translation_map is not None and _vn_translation_sig == sig:
            return _vn_translation_map
        _vn_translation_map = {}
        _vn_translation_map_by_war = {}
        _vn_translation_sig = sig
        # Source texts: EN for NA wars, JP for JP-only wars. Either file
        # may be absent (the user only copies the ones they translate).
        src_all = {}
        for fname in ("texts_en_all.json", "texts_jp_only.json"):
            try:
                with renpy.open_file(fname) as f:
                    src_all.update(_json.load(f) or {})
            except Exception:
                pass
        # Old RU source for Fuyuki (war 100): its scripts are already RU in
        # the cache, so the lines the game displays are OLD RU, not EN --
        # and an EN-keyed map can never match them. texts_ru_fuyuki.json
        # holds that old translation ({100: {L-id: OLD RU}}), so the map
        # below can also point OLD RU -> NEW RU.
        old_ru_all = {}
        try:
            with renpy.open_file("texts_ru_fuyuki.json") as f:
                old_ru_all = _json.load(f) or {}
        except Exception:
            pass
        # RU translations: modular per-war files in game/translations/,
        # plus the legacy single game/texts_ru.json. The built-in folder
        # is read two ways: the live filesystem (PC, so edits while the
        # game runs are picked up) and the Ren'Py loader (Android APK,
        # where os.listdir cannot see the folder at all) -- see
        # _load_translations_dir / _load_builtin_translations below.
        import os
        ru_all = {}
        def _merge_ru(data):
            # Merge {warId: {L-id: RU}} per war, not wholesale: two files
            # may cover the same war, and their L-ids must combine.
            if not isinstance(data, _builtins.dict):
                return
            for wid, lines in data.items():
                if not isinstance(lines, _builtins.dict):
                    continue
                if wid in ru_all and isinstance(ru_all[wid], _builtins.dict):
                    ru_all[wid].update(lines)
                else:
                    ru_all[wid] = dict(lines)
        def _load_translations_dir(trans_dir):
            # Load every *.json in one translations folder into ru_all.
            # Missing/unreadable folder: silently nothing (the caller may
            # pass a second folder that does exist).
            if not trans_dir:
                return
            try:
                if not os.path.isdir(trans_dir):
                    # The folder ships empty with the reader, but a fresh
                    # install or a deleted folder must not silently drop
                    # every modular translation (os.listdir would raise and
                    # the whole block is swallowed below). Create it so
                    # there is always a place to drop a translation into.
                    try:
                        os.makedirs(trans_dir, exist_ok=True)
                    except Exception:
                        pass
                for name in sorted(os.listdir(trans_dir)):
                    if not name.lower().endswith(".json"):
                        continue
                    try:
                        with open(os.path.join(trans_dir, name), encoding="utf-8") as f:
                            data = _json.load(f)
                    except Exception:
                        continue
                    # json.load gives plain dicts; in .rpy `dict` is
                    # RevertableDict, so isinstance needs builtins.dict.
                    if not isinstance(data, _builtins.dict):
                        continue
                    if data and all(isinstance(v, _builtins.dict) for v in data.values()):
                        # {warId: {L-id: RU}} (the export format).
                        _merge_ru(data)
                    else:
                        # {L-id: RU} (flat): war id from the file name.
                        m = _re.search(r"\d+", name)
                        if m:
                            _merge_ru({m.group(0): data})
            except Exception:
                pass
        def _load_builtin_translations():
            # Built-in game/translations/ through the Ren'Py loader. On PC
            # this reads the same files as _load_translations_dir (harmless
            # duplicate); on Android the folder lives inside the APK, where
            # os.listdir cannot see it, so this is the only way the
            # built-in translations load at all. The loader's file list is
            # fixed at startup, so files added while the game runs are
            # picked up by _load_translations_dir, not here.
            #
            # Open each expected file directly by war id (ids from the
            # source texts above). Do NOT rely on renpy.list_files()
            # here: on Android the loader's list can be incomplete when
            # the war list first renders, and a file missed there stays
            # missed -- the map (and the RU badge) then never see it.
            # A direct open finds an APK asset regardless of list timing.
            for _wid in (src_all or {}):
                _rel = "translations/texts_%s_ru.json" % _wid
                try:
                    with renpy.open_file(_rel) as _f:
                        _data = _json.load(_f)
                except Exception:
                    continue
                if not isinstance(_data, _builtins.dict):
                    continue
                if _data and all(isinstance(v, _builtins.dict) for v in _data.values()):
                    _merge_ru(_data)
                else:
                    _merge_ru({str(_wid): _data})
            try:
                names = renpy.list_files() or []
            except Exception:
                return
            for rel in names:
                if not rel.lower().endswith(".json"):
                    continue
                if not rel.startswith("translations/"):
                    continue
                try:
                    with renpy.open_file(rel) as f:
                        data = _json.load(f)
                except Exception:
                    continue
                if not isinstance(data, _builtins.dict):
                    continue
                if data and all(isinstance(v, _builtins.dict) for v in data.values()):
                    # {warId: {L-id: RU}} (the export format).
                    _merge_ru(data)
                else:
                    # {L-id: RU} (flat): war id from the file name.
                    m = _re.search(r"\d+", rel)
                    if m:
                        _merge_ru({m.group(0): data})
        try:
            with open(os.path.join(renpy.config.gamedir, "texts_ru.json"), encoding="utf-8") as f:
                _merge_ru(_json.load(f) or {})
        except Exception:
            pass
        # Built-in folder: live filesystem (PC, hot-reload) AND the Ren'Py
        # loader (Android APK, where os.listdir cannot see the folder).
        # Then the user-accessible Android folder (later files win per L-id).
        _load_translations_dir(os.path.join(renpy.config.gamedir, "translations"))
        _load_builtin_translations()
        _load_translations_dir(_vn_android_translations_dir())
        for war_id, ru_lines in (ru_all or {}).items():
            en_lines = (src_all or {}).get(war_id) or (src_all or {}).get(str(war_id)) or {}
            old_lines = (old_ru_all or {}).get(war_id) or (old_ru_all or {}).get(str(war_id)) or {}
            # Per-war map: the same source line can appear in several wars
            # with different translations (e.g. "Heed my words." is
            # Orleans L1 and war 204 L4379). The global map can only hold
            # one of them, so each war keeps its own: the current war's
            # translation wins, the global map is only the fallback.
            per_war = _vn_translation_map_by_war.setdefault(str(war_id), {})
            for lid, ru_text in (ru_lines or {}).items():
                if not ru_text:
                    continue
                en_text = en_lines.get(lid)
                if en_text:
                    _vn_translation_map[_vn_strip_tags(en_text)] = ru_text
                    per_war[_vn_strip_tags(en_text)] = ru_text
                # Fuyuki's displayed lines are OLD RU, not EN: point them
                # at the NEW RU too, or the translation is never consulted.
                old_text = old_lines.get(lid)
                if old_text:
                    _vn_translation_map[_vn_strip_tags(old_text)] = ru_text
                    per_war[_vn_strip_tags(old_text)] = ru_text
        return _vn_translation_map

    def _vn_translation_map_for_war(war_id):
        # {stripped source: RU} for one war, or {} when there is none.
        # Builds (and refreshes) the maps through vn_translation_map().
        if war_id is None:
            return {}
        vn_translation_map()
        return (_vn_translation_map_by_war or {}).get(str(war_id)) or {}

    def vn_reload_translations():
        # Drop the cached translation map (and its fingerprint) so the
        # next lookup rebuilds it from the files on disk. Call after
        # importing, removing or editing a translation file. The map
        # normally rebuilds itself via _vn_translation_signature, this
        # is the explicit nudge (e.g. a file replaced with identical
        # mtime/size, which the fingerprint cannot see).
        global _vn_translation_map, _vn_translation_map_by_war, _vn_translation_sig
        _vn_translation_map = None
        _vn_translation_map_by_war = None
        _vn_translation_sig = None

    def vn_clear_ru_war_cache():
        # Drop the per-war RU-availability cache (call after importing or
        # removing a translation file, so the war list re-checks).
        _vn_ru_war_cache.clear()
        vn_reload_translations()

    def vn_war_has_ru(war_id):
        """True when a RU translation file exists for this war.

        File-existence check only (no content load): the per-war file
        game/translations/texts_<warId>_ru.json, built-in or in the
        Android external translations folder. A file of 100 bytes or
        less is an empty {warId: {}} stub, not a translation. Cached
        per session; vn_clear_ru_war_cache() drops it after an
        import/remove.
        """
        key = str(war_id)
        if key in _vn_ru_war_cache:
            return _vn_ru_war_cache[key]
        # Built-in translation (static list): no file I/O at all, so the
        # badge shows even when the loader's file list is incomplete.
        if key in _VN_RU_WAR_IDS:
            _vn_ru_war_cache[key] = True
            return True
        import os
        fname = "texts_%s_ru.json" % key
        found = False
        for trans_dir in (os.path.join(renpy.config.gamedir, "translations"),
                          _vn_android_translations_dir()):
            if not trans_dir:
                continue
            try:
                p = os.path.join(trans_dir, fname)
                if os.path.isfile(p) and os.path.getsize(p) > 100:
                    found = True
                    break
            except Exception:
                pass
        if not found:
            # Built-in (APK on Android): the folder is inside the APK, not
            # on the filesystem, so os.path.isfile cannot see it. Open it
            # directly through the Ren'Py loader instead -- and do NOT
            # gate on renpy.list_files(): on Android the loader's list
            # can be incomplete when the war list first renders (and a
            # cached set would keep the miss for the whole session), so
            # a badge built off it stays hidden even though the file is
            # there. A direct open finds an APK asset regardless of list
            # timing. Confirm it is a real translation (>100 bytes), not
            # an empty {warId: {}} stub.
            try:
                with renpy.open_file("translations/" + fname) as f:
                    if len(f.read()) > 100:
                        found = True
            except Exception:
                pass
        _vn_ru_war_cache[key] = found
        return found

    def vn_translate_text(text):
        """RU override for a displayed line, or the original text when there is none.

        The displayed text carries the parser's {color} markup and the
        [line N] dash rule; the map keys are plain source text, so lookup
        normalises both away (see _vn_strip_tags). The returned translation
        is converted back to display markup and gets its dash rule restored.
        When the RU override is switched off (vn_ru_enabled False), the
        original text is returned unchanged.

        The same source line can appear in several wars with different
        translations, so the lookup is war-scoped: the war being read
        (active_war) wins, the global map is only the fallback for lines
        the current war does not translate.
        """
        if not text:
            return text
        if not renpy.store.vn_ru_enabled:
            return text
        m = vn_translation_map()
        if not m and not _vn_translation_map_by_war:
            return text
        try:
            _aw = renpy.store.active_war
            _wid = _aw.get("id") if _aw else None
        except Exception:
            _wid = None
        _per_war = _vn_translation_map_for_war(_wid) if _wid is not None else {}
        hit = _per_war.get(_vn_strip_tags(text)) if _per_war else None
        if not hit:
            hit = m.get(_vn_strip_tags(text))
        if hit:
            return _vn_reapply_dashes(text, _vn_to_display_markup(hit))
        # [servantName ...] inline: the parser inserts the true name,
        # the export key has a gap where the tag was. Retry with the
        # inserted name removed so those lines keep their translation.
        _alt = text
        for _form in _VN_SERVANT_NAME_FORMS:
            _alt = _alt.replace(_form, "")
        if _alt != text:
            hit = _per_war.get(_vn_strip_tags(_alt)) if _per_war else None
            if not hit:
                hit = m.get(_vn_strip_tags(_alt))
            if hit:
                return _vn_reapply_dashes(text, _vn_to_display_markup(hit))
        try:
            _norm = _vn_strip_tags(normalize_choice_text(text))
        except Exception:
            _norm = None
        if _norm:
            hit = _per_war.get(_norm) if _per_war else None
            if not hit:
                hit = m.get(_norm)
        if hit:
            return _vn_reapply_dashes(text, _vn_to_display_markup(hit))
        return text

    def vn_text_cps():
        """Ren'Py text speed preference: characters per second, 0 = instant (FGO default ~30)."""
        try:
            cps = int(round(float(preferences.text_cps)))
        except Exception:
            cps = 30
        return max(0, cps)

    def vn_text_speed_setting():
        """FGO-equivalent speed setting (cps / 10, as 3.0 = 30 cps) for the auto-wait formula."""
        cps = vn_text_cps()
        if cps <= 0:
            return 5.0
        return max(0.5, min(5.0, cps / 10.0))

    def vn_auto_wait_seconds():
        """InitMessageManager / GetAutoWaitTime: autoWaitSetting * 0.2 + 0.03125 * chars / (textSpeed / 3)."""
        setting = max(0.0, min(3.0, vn_float(renpy.store.vn_auto_wait, 0.0)))
        chars = len(renpy.store.vn_msg_text or "")
        speed = max(0.5, vn_text_speed_setting())
        return setting * 0.2 + 0.03125 * chars / (speed / 3.0)

    def vn_apply_player_settings():
        """Push the master name / gender into the script parser (used when a phase script is parsed)."""
        import fgo_parser
        fgo_parser.PLAYER_NAME = str(renpy.store.vn_player_name or "Fujimaru")
        fgo_parser.PLAYER_GENDER_INDEX = 1 if int(renpy.store.vn_player_gender or 0) else 0

    def vn_settings_changed():
        """Persist the reader settings to config.json and apply them."""
        try:
            renpy.store.vn_auto_wait = float(int(round(vn_float(renpy.store.vn_auto_wait, 0.0))))
            config_update("autoWait", renpy.store.vn_auto_wait)
            config_update("masterName", str(renpy.store.vn_player_name or ""))
            config_update("masterGender", int(renpy.store.vn_player_gender or 0))
            config_update("requireInput", bool(renpy.store.vn_require_input))
            config_update("offline", bool(renpy.store.vn_offline))
            config_update("ruEnabled", bool(renpy.store.vn_ru_enabled))
            api = getattr(renpy.store, "_atlas_api", None)
            if api is not None:
                api.offline = bool(renpy.store.vn_offline)
        except Exception:
            pass
        vn_apply_player_settings()

    def vn_retranslate_current():
        """Re-display the current line after the RU toggle changed.

        The line is re-translated from its stored source text
        (vn_msg_text_src), so switching to Original shows the EN/JP of
        the line just read, and switching back restores the RU. Does
        nothing when no message is on screen.
        """
        try:
            src = renpy.store.vn_msg_text_src
            if not src or not renpy.store.vn_msg_visible:
                return
            text = vn_translate_text(src)
            renpy.store.vn_msg_text = text
            renpy.store.vn_msg_disp = vn_build_message_disp(text, renpy.store.vn_msg_inline_src)
            renpy.store.vn_text_done_at = None
            renpy.restart_interaction()
        except Exception:
            pass

    def vn_set_ru_enabled(enabled):
        """Toggle the RU translation override and re-display the current line."""
        renpy.store.vn_ru_enabled = bool(enabled)
        try:
            config_update("ruEnabled", bool(enabled))
        except Exception:
            pass
        vn_retranslate_current()

    def vn_confirm_player_name():
        """Save the Master Name from the entry dialog (empty input keeps the old name)."""
        name = (renpy.store.vn_name_entry_text or "").strip()
        if name:
            renpy.store.vn_player_name = name
        vn_settings_changed()

    def vn_set_language(region):
        """Switch Atlas region immediately and discard UI data from the old region."""
        region = str(region or "NA").upper()
        if region not in ("NA", "JP") or region == renpy.store.lang:
            return
        renpy.store.lang = region
        renpy.store.vn_language_changed = True
        config_update("language", region)
        renpy.store._atlas_api = AtlasAPI(region=region)
        renpy.store._atlas_api.offline = bool(renpy.store.vn_offline)
        renpy.store.war_list = []
        renpy.store.war_load_error = None
        renpy.store.selected_war_id = 0
        renpy.store.resume_marker = None
        vn_clear_chapter_select()
        renpy.restart_interaction()

    def vn_scroll_time():
        setting = max(0.5, float(VN_SCROLL_SPEED_SETTING))
        if setting >= 5.0:
            return 0.1
        return max(0.1, 0.3 / (setting / 3.0))

    def vn_text_width():
        return vn_px(VN_DISP_W)

    def vn_line_pitch():
        return vn_px(VN_LINE_PITCH)

    def vn_visible_height():
        return vn_px(VN_DISP_H)

    def vn_text_top_offset():
        """Y of the first label inside the text rect: startPosition (ruby + 2) minus the leading Ren'Py adds
        above the line, so the glyph box lands where NGUI's label top is."""
        return vn_px(VN_LINE_START_Y + VN_GLYPH_ADJUST) - vn_ensure_metrics()

    _vn_metrics = {"leading": None}

    def vn_ensure_metrics():
        """Measure the font's natural line height once and derive the leading that gives FGO's pitch."""
        if _vn_metrics["leading"] is not None:
            return _vn_metrics["leading"]
        leading = int(round((VN_LINE_PITCH - VN_FONT_SIZE) * upscale_ratio)) - int(VN_LINE_SPACING * upscale_ratio)
        try:
            probe = Text("Ag\nAg", style="vn_msg_text", slow=False, substitute=False, line_leading=0)
            renpy.render(probe, vn_text_width(), 4000, 0, 0)
            lines = vn_layout_lines(probe)
            if len(lines) >= 2:
                natural = lines[1][0] - lines[0][0]
                leading = max(0, int(math.ceil(vn_line_pitch() - natural)))
        except Exception:
            pass
        _vn_metrics["leading"] = leading
        return leading

    def vn_layout_lines(text_disp):
        """(y, height, max_time) per laid-out line, in virtual (1280x720) pixels. Text.get_layout() is in drawable
        pixels (window size dependent); the size-only virtual layout carries no line data, so scale instead."""
        layout = text_disp.get_layout()
        if layout is None:
            return []
        ratio = getattr(renpy.display.draw, "draw_per_virt", None) or 1.0
        return [(float(l.y) / ratio, float(l.height) / ratio, float(l.max_time)) for l in layout.lines]

    def vn_on_slow_done():
        if renpy.store.vn_text_done_at is not None:
            return   # a duplicate render's child can fire this again; act once per message
        renpy.store.vn_text_done_at = vn_now()
        renpy.store.vn_msg_forced = True   # ReturnScroll snaps to the newest line (fastScrollTime 0)
        body = renpy.store.vn_msg_body
        if body is not None:
            body.force_complete()
        renpy.restart_interaction()   # re-evaluate vn_message so the next-mark shows

    def vn_measure_lines(text_disp):
        """Lay the text out once to learn where each wrapped line sits and when it finishes typing."""
        try:
            renpy.render(text_disp, vn_text_width(), 4000, 0, 0)
            return vn_layout_lines(text_disp)
        except Exception:
            return []

    def vn_gate_eff_and_hold(steps, now=None):
        """Manual scroll: the effective typewriter time and whether the message is frozen at a gate.

        A "gate" is the bottom of the visible window (the start of the next unreleased roll). Time flows
        normally until it reaches a gate, then freezes there until the reader releases it; each release
        resumes the clock from that gate's boundary. This is a *pure* function of the store plus the wall
        clock, so it is safe to call from render() even when a screen renders a duplicate of the body
        (the reason the whole-message fast-forward flag also lives in the store, as vn_msg_forced)."""
        if now is None:
            now = vn_now()
        released = int(renpy.store.vn_msg_gates_released)
        if released <= 0:
            eff = now - float(renpy.store.vn_msg_start_wall)
        else:
            prev_gate = steps[released - 1][0]
            eff = prev_gate + (now - float(renpy.store.vn_msg_last_release_wall))
        holding = False
        if released < len(steps):
            gate = steps[released][0]
            if eff >= gate:
                eff = gate
                holding = True
        return eff, holding

    def vn_gate_active():
        """True while a manual-scroll message is mid-flight (gated, AUTO off, not finished)."""
        body = renpy.store.vn_msg_body
        return (body is not None and getattr(body, "gated", False)
                and not renpy.store.vn_auto_mode and renpy.store.vn_text_done_at is None)

    def vn_msg_is_holding():
        """True while the typewriter is frozen at a gate waiting for the reader (drives the next-mark)."""
        if not vn_gate_active():
            return False
        _, holding = vn_gate_eff_and_hold(renpy.store.vn_msg_body.steps)
        return holding

    class VNTextBody(renpy.display.layout.Container):
        """Message body: blits the text with a vertical scroll offset. `steps` is a list of
        (start_time, distance) rolls; each takes `roll_t` seconds with NGUI EaseInOut. `clock` is
        "st" (the AdjustTimes-rebased clock the typewriter uses) or "wall" (wall clock since creation).

        `base` is a constant scroll applied before the steps: the roll-out (vn_page_roll_out) uses it to
        start the outgoing text at the offset it already had on screen, so a scrolled message rolls away
        from where it sits instead of snapping back to its first lines.

        `gated` is FGO's manual scroll: when set, the typewriter and the roll both freeze at each roll
        boundary (the bottom of the visible window) until the reader taps. It is only honoured while AUTO
        mode is off, so AUTO and manual scroll never fight.

        render() is side-effect free: all gate state (release count, timestamps, the whole-message
        fast-forward flag) lives in the store and is written only by VNAdvance, so a duplicated render of
        this displayable behaves identically to the real one."""

        def __init__(self, child, steps, roll_t, clock="st", top=0, base=0, gated=False, pauses=(), **properties):
            super(VNTextBody, self).__init__(**properties)
            self.add(child)
            self.steps = list(steps)
            # Mid-line [wt] holds (vn_split_inline_waits): steps and gates are in elapsed time, the
            # typewriter child gets vn_text_time of it.
            self.pauses = list(pauses)
            self.roll_t = float(roll_t)
            self.clock = clock
            self.top = int(top)
            self.base = int(base)
            self.gated = bool(gated)
            self.t0 = vn_now()
            self.forced = False

        def force_complete(self):
            """isFastMessageRequest: a tap during typing shows the whole message and ReturnScroll snaps to
            the newest line (fastScrollTime is 0 for the main window)."""
            self.forced = True
            renpy.redraw(self, 0)

        def _offset_at(self, t):
            """Returns (scroll offset, still animating, offset of the rolls that have fully completed)."""
            # Screens may render a duplicate of this displayable, so the fast-forward flag lives in the store.
            if self.forced or (self.clock == "st" and renpy.store.vn_msg_forced):
                total = int(round(sum(dy for _, dy in self.steps)))
                return self.base + total, False, total
            offset = 0.0
            done = 0.0
            running = False
            for start, dy in self.steps:
                if t < start:
                    running = True
                    break
                f = (t - start) / self.roll_t if self.roll_t > 0 else 1.0
                if f >= 1.0:
                    offset += dy
                    done += dy
                else:
                    running = True
                    f = f * f * (3 - 2 * f)
                    offset += dy * f
            return self.base + int(round(offset)), running, int(round(done))

        def render(self, width, height, st, at):
            if self.forced or (self.clock == "st" and renpy.store.vn_msg_forced):
                # Reveal the whole message at once (feed the typewriter a time far past its end).
                child_st = 1.0e7
                offset, running, done = self._offset_at(0.0)
            elif self.gated and not renpy.store.vn_auto_mode:
                eff, holding = vn_gate_eff_and_hold(self.steps)
                child_st = vn_text_time(eff, self.pauses)
                offset, running, done = self._offset_at(eff)
                running = (running and not holding) or (bool(self.pauses) and eff < self.pauses[-1][1])
            else:
                base_t = st if self.clock == "st" else (vn_now() - self.t0)
                if self.pauses:
                    # Wall clock, so a tap can seek to the next [wt] (vn_msg_seek).
                    base_t = vn_now() - float(renpy.store.vn_msg_start_wall)
                child_st = vn_text_time(base_t, self.pauses)
                offset, running, done = self._offset_at(base_t)
                running = running or (bool(self.pauses) and base_t < self.pauses[-1][1])

            cr = renpy.render(self.child, width, height, child_st, at)
            # Lines whose roll has finished are dropped entirely (their descenders would otherwise peek
            # in at the top of the window, which NGUI's tighter label boxes never do).
            if 0 < done < cr.height:
                # Also eat most of the leading gap above the first visible line: glyph descenders overhang
                # the layout's line box by a few pixels.
                cut = min(cr.height - 1, done + max(0, vn_ensure_metrics() - 6))
                cr = cr.subsurface((0, cut, cr.width, cr.height - cut))
                offset -= cut
            rv = renpy.Render(cr.width, max(1, cr.height + self.top))
            rv.blit(cr, (0, self.top - offset))
            self.offsets = [(0, self.top - offset)]
            if running:
                renpy.redraw(self, 0)
            return rv

    import re
    _VN_MARKUP_RE = re.compile(r"\{\{|\{[^{}]*\}")

    def vn_inline_command_times(text, inline, cps):
        """[[typewriter_time, token], ...] for inline commands at character offsets into `text`: the time the
        character just before each one is typed (0 at the start of the line, or with instant text). Timing
        only depends on the glyphs, so the prefix is laid out with its markup removed."""
        timed = []
        for off, token in inline or []:
            t = 0.0
            prefix = text[:int(off)]
            if cps > 0 and prefix:
                plain = _VN_MARKUP_RE.sub(lambda m: m.group(0) if m.group(0) == "{{" else "", prefix)
                if plain:
                    probe = Text(plain, style="vn_msg_text", substitute=False, line_leading=vn_ensure_metrics(),
                                 slow_cps=cps, slow=True)
                    lines = vn_measure_lines(probe)
                    if lines:
                        t = max(l[2] for l in lines)
            timed.append([t, token])
        timed.sort(key=lambda e: e[0])
        return timed

    def vn_inline_wt_seconds(token):
        """A mid-line [wt N] becomes [wait time N] on a message line: waitCount drops by delta * GetTextSpeed
        (max(speed, ScenarioTextSpeedLow) / ScenarioTextSpeedDefault), so it lasts N at the default speed.
        At the top text speed the wait is zeroed."""
        parts = token.split()
        secs = max(0.0, vn_float(parts[1], 0.0)) if len(parts) >= 2 else 0.0
        speed = vn_text_speed_setting()
        if vn_text_cps() <= 0 or speed >= 5.0:
            return 0.0
        return secs / (speed / 3.0)

    def vn_split_inline_waits(timed):
        """Splits typewriter-timed inline tokens into commands and mid-line [wt] pauses. Returns
        ([[elapsed_time, token], ...], [(pause_start, pause_end, text_time), ...]) where elapsed time counts
        the pauses before each entry; a command written before a [wt] runs before it, one after runs after."""
        commands = []
        pauses = []
        held = 0.0
        for t, token in timed:
            if token.split()[0].lower() == "wt":
                d = vn_inline_wt_seconds(token)
                if d > 0.0:
                    pauses.append((t + held, t + held + d, t))
                    held += d
            else:
                commands.append([t + held, token])
        return commands, pauses

    def vn_text_time(elapsed, pauses):
        """Typewriter time after `elapsed` seconds of the message: the clock stands still inside a pause."""
        t = elapsed
        for start, end, text_t in pauses:
            if elapsed < start:
                break
            if elapsed < end:
                # Ren'Py shows the next glyph at exactly text_t, so hold just short of it.
                return text_t - 0.001
            t -= end - start
        return t

    def vn_elapsed_time(text_t, pauses):
        """Inverse of vn_text_time for a line start: a pause at or before `text_t` delays it."""
        return text_t + sum(end - start for start, end, t in pauses if t <= text_t)

    def vn_msg_pause_at(eff):
        """(inside a pause, start of the next pause or None) for the current message at elapsed time eff."""
        for start, end, _ in renpy.store.vn_msg_pauses or []:
            if start <= eff < end:
                return True, None
            if eff < start:
                return False, start
        return False, None

    def vn_msg_seek(eff, steps):
        """Moves the current message's elapsed-time anchor so its clock reads `eff` now."""
        released = int(renpy.store.vn_msg_gates_released)
        if released <= 0:
            renpy.store.vn_msg_start_wall = vn_now() - eff
        else:
            renpy.store.vn_msg_last_release_wall = vn_now() - (eff - steps[released - 1][0])

    def vn_build_message_disp(text, inline=None):
        leading = vn_ensure_metrics()
        cps = vn_text_cps()
        # slow_abortable is off: every tap goes through VNAdvance so completion, manual-scroll gates and
        # node advance are all driven from one place (Ren'Py's own click-to-finish would ignore the gates).
        text_disp = Text(text, style="vn_msg_text", substitute=False, line_leading=leading,
                         slow_cps=cps if cps > 0 else 0, slow_done=vn_on_slow_done,
                         slow=(cps > 0), slow_abortable=False)
        lines = vn_measure_lines(text_disp)
        renpy.store.vn_msg_last_line_y = int(lines[-1][0]) if lines else 0

        # ReturnScroll: once a line beyond the visible ones starts typing, roll up one pitch
        # (0.3 s EaseInOut) so the newest line sits at the bottom.
        roll_t = vn_scroll_time()
        # Inline [messageShake]s fire as the typewriter reaches them (vn_msg_shake_promote, driven by the
        # vn_message shake transform); mid-line [wt]s hold the typewriter, so everything after them is later.
        commands, pauses = vn_split_inline_waits(vn_inline_command_times(text, inline, cps))
        schedule = []
        for i in range(VN_VISIBLE_LINES, len(lines)):
            start = lines[i - 1][2] if cps > 0 else 0.0
            # Roll distance is the MEASURED gap to the next line, not the
            # nominal VN_LINE_PITCH: the font's real pitch (NotoSansCJKjp
            # 29px + line_spacing) is ~63 px, while VN_LINE_PITCH is 56 px,
            # so every roll under-scrolled by ~7 px and long lines sank
            # further down the window with each roll ("строки съезжают"
            # past 3 lines; 2 rolls = ~14 px, and it grows with length).
            dy = int(round(lines[i][0] - lines[i - 1][0]))
            schedule.append((vn_elapsed_time(start, pauses), dy))

        renpy.store.vn_msg_forced = False
        renpy.store.vn_msg_gates_released = 0
        renpy.store.vn_msg_start_wall = vn_now()
        renpy.store.vn_msg_last_release_wall = vn_now()
        renpy.store.vn_msg_shake_pending = commands
        renpy.store.vn_msg_pauses = pauses
        # Final scroll once every line has rolled up: where the roll-out for the next same-speaker line
        # must begin so it continues from the on-screen position instead of jumping to the top.
        renpy.store.vn_msg_scroll = int(round(sum(dy for _, dy in schedule)))
        # Manual scroll only kicks in when there is something to scroll and AUTO mode is off.
        gated = bool(renpy.store.vn_require_input) and not renpy.store.vn_auto_mode and len(schedule) > 0
        body = VNTextBody(text_disp, schedule, roll_t, clock="st", top=vn_text_top_offset(), gated=gated,
                          pauses=pauses)
        renpy.store.vn_msg_body = body
        return renpy.display.layout.AdjustTimes(body, None, None)

    def vn_message_off():
        """[messageOff] / ClearText: instant hide, text cleared, talk name forgotten. The MessageShake node is
        not touched by ClearText, so a running [messageShake] carries on."""
        vn_msg_shake_promote(flush=True)
        renpy.store.vn_msg_visible = False
        renpy.store.vn_msg_disp = None
        renpy.store.vn_msg_body = None
        renpy.store.vn_msg_pauses = []
        renpy.store.vn_msg_text = ""
        renpy.store.vn_msg_speaker = ""
        renpy.store.vn_msg_last_name = ""
        renpy.store.vn_msg_last_slot = None
        renpy.store.vn_text_done_at = None
        renpy.store.vn_msg_scroll = 0
        renpy.store.vn_msg_gates_released = 0
        renpy.store.vn_msg_start_wall = vn_now()
        renpy.store.vn_msg_last_release_wall = vn_now()

    def vn_page_roll_out():
        """Same speaker: PageScroll the old text up and out, then the new text starts fresh."""
        if vn_skipping():
            return
        dur = vn_scroll_time()
        dy = renpy.store.vn_msg_last_line_y + vn_visible_height() // 2   # (startPos - dispPos) + dispSize.y / 2
        # The message may already be scrolled (it ran past the visible window); begin the roll-out from
        # that offset so it slides away from where it sits instead of snapping back to the first lines.
        base = int(renpy.store.vn_msg_scroll or 0)
        remaining = max(0, dy - base)
        old = Text(renpy.store.vn_msg_text, style="vn_msg_text", slow=False, substitute=False,
                   line_leading=vn_ensure_metrics())
        renpy.store.vn_msg_disp = VNTextBody(old, [(0.0, remaining)], dur, clock="wall",
                                             top=vn_text_top_offset(), base=base)
        renpy.store.vn_wait_until = vn_now() + dur
        renpy.pause(dur, hard=True)

    def vn_mask_is_opaque():
        anim = renpy.store.vn_mask
        if not anim:
            return False
        value, running = vn_anim_value(anim)
        return (not running) and value >= 1.0

    def vn_show_message(name, slot, text, inline=None):
        text = vn_translate_text(text)
        # Every command of the previous line has run by the time it was dismissed.
        vn_msg_shake_promote(flush=True)
        # [maskin] is used around FGO's name-entry dialog ([input name] ... [label inputName]); the game
        # lifts the CommonUI mask when that dialog closes. The reader has no dialog, so lift it before
        # the next message (MaskFade fade-in, DEFAULT_FADE_TIME).
        if vn_mask_is_opaque():
            vn_start_mask((renpy.store.vn_mask or {}).get("color", "black"), False, VN_DEFAULT_FADE_TIME)
            vn_wait_for("mask")
        # talkName3 waits for in-flight loads/fades (isWaitTalkMoveAlpha) before switching the highlight.
        vn_wait_for("charaFade")
        vn_apply_talk_line(name, slot)
        if renpy.store.vn_msg_visible and renpy.store.vn_msg_text and vn_is_equal_talk_name(name, slot):
            vn_page_roll_out()
        # ClearText + SetTalkName + AddText: all instant.
        # Display name is translated (vn_translate_speaker); the original
        # name above still drives the talk highlight / slot matching, which
        # compares against the English chara definitions.
        renpy.store.vn_msg_speaker = vn_translate_speaker(name)
        renpy.store.vn_msg_text = text
        renpy.store.vn_msg_last_name = name or ""
        renpy.store.vn_msg_last_slot = slot
        renpy.store.vn_text_done_at = None
        renpy.store.vn_msg_disp = vn_build_message_disp(text, inline)
        renpy.store.vn_msg_visible = True
        # A script that never fades in would otherwise stay black.
        if renpy.store.vn_fade and not renpy.store.vn_phase_fade_seen:
            renpy.store.vn_fade = None

    def vn_complete_message():
        """Instantly reveal the whole message (auto-scroll tap, or a manual-scroll tap with no gate left).
        The flag lives in the store so a duplicated render honours it too; force_complete covers the
        real instance."""
        renpy.store.vn_msg_forced = True
        body = renpy.store.vn_msg_body
        if body is not None:
            body.force_complete()

    class VNAutoAdvance(Action):
        """AUTO: the wait has elapsed; FGO still holds the line while a voice is playing."""
        def __call__(self):
            if vn_voice_busy():
                if not renpy.store.vn_auto_voice_hold:
                    renpy.store.vn_auto_voice_hold = True
                    renpy.restart_interaction()
                return None
            return True

    class VNAdvance(Action):
        """Tap to continue. One tap handles, in order: finishing the typewriter (or filling the visible
        window in manual scroll), releasing a manual-scroll gate, and advancing to the next line. Ignored
        for defaultKeyDelayTime after the text finished."""
        def __call__(self):
            # Skip mode: instantly complete and advance
            if vn_skipping():
                vn_complete_message()
                if renpy.store.vn_text_done_at is None:
                    renpy.store.vn_text_done_at = vn_now()
                return True

            done = renpy.store.vn_text_done_at
            if done is not None:
                # Text fully shown: the next tap advances the line (after the key-delay grace period).
                if vn_now() - done < VN_KEY_DELAY:
                    return None
                return True

            # Text is still being revealed.
            body = renpy.store.vn_msg_body
            gated = body is not None and body.gated and not renpy.store.vn_auto_mode
            steps = body.steps if body is not None else []
            released = int(renpy.store.vn_msg_gates_released)
            if gated:
                eff, holding = vn_gate_eff_and_hold(steps)
                if holding:
                    # Frozen at the bottom of the visible window: release one roll and resume typing
                    # from that boundary.
                    renpy.store.vn_msg_gates_released = released + 1
                    renpy.store.vn_msg_last_release_wall = vn_now()
                    renpy.restart_interaction()
                    return None
            else:
                eff = vn_now() - float(renpy.store.vn_msg_start_wall)

            # A mid-line [wt] is [wait time] (not skippableTime): a tap never shortens it, and a tap while
            # typing toward one only fills the text up to it.
            in_pause, next_pause = vn_msg_pause_at(eff)
            if in_pause:
                return None
            gate = steps[released][0] if gated and released < len(steps) else None
            if next_pause is not None and (gate is None or next_pause < gate):
                vn_msg_seek(next_pause, steps)
                renpy.restart_interaction()
                return None

            if gated:
                if gate is not None:
                    # Still typing toward a gate: fast-forward to fill the visible window, then hold there
                    # (do NOT auto-advance to the next line). Rewind the relevant time anchor so the pure
                    # eff computation lands exactly on the gate and stays clamped.
                    vn_msg_seek(gate, steps)
                    renpy.restart_interaction()
                    return None
                # No gate left: reveal the rest of the (last) line at once.
                vn_complete_message()
                return None

            # Auto-scroll (default) mode: a tap completes the whole message instantly.
            vn_complete_message()
            return None


    def vn_say(node, api):
        speaker = node.get("speaker") or ""
        # Keep the untranslated source so the RU toggle can re-display
        # this line in the other language without advancing.
        renpy.store.vn_msg_text_src = node.get("text") or ""
        renpy.store.vn_msg_inline_src = node.get("inline_cmds")
        text = vn_translate_text(node.get("text") or "")
        if not text:
            return
        # An unrendered effect's timing never leaks past the dialogue it introduced.
        renpy.store.vn_unrendered_wait = False
        renpy.store.vn_unrendered_movie = False
        vn_apply_music_flag(get_scene_music_flag(node, api))
        vn_apply_inline_tags(node, api)
        record_dialogue(speaker, text, node.get("text") or "")
        vn_show_message(speaker, node.get("speaker_slot"), text, node.get("inline_cmds"))
        # Commands before the first character ([charaFace A 3]Hello) apply before the line is first drawn.
        vn_msg_shake_promote()
        if vn_skipping():
            # Skip mode: complete text instantly and advance after a brief display pause
            vn_complete_message()
            vn_msg_shake_promote(flush=True)
            if renpy.store.vn_text_done_at is None:
                renpy.store.vn_text_done_at = vn_now()
            renpy.pause(0.02, hard=True)
            return
        renpy.store.vn_show_next_mark = True
        renpy.store.vn_auto_voice_hold = False
        renpy.call_screen("reader_advance")
        # The line's remaining inline commands have all run before the next script command does.
        vn_msg_shake_promote(flush=True)
        renpy.store.vn_show_next_mark = False
        renpy.store.vn_auto_voice_hold = False
        # The [k] touch wait ends: if isBusyVoice, stopVoiceAll(0) (a voice never outlives its line).
        vn_voice_stop()

    def vn_choose(options):
        # The choice screen waits for input even when skip is enabled. Keep the
        # toggle live so its indicator stays visible and Tab can change it.
        return renpy.call_screen("reader_choice", options)

    def vn_record_choice(selected):
        """JumpScriptSwitchCase: a menu after [input selectBranch] stores its 0-based index in the static
        select-branch index and the INPUT_SELECT_BRANCH flag (later scripts branch on it)."""
        if renpy.store.vn_select_branch_pending and selected is not None:
            renpy.store.vn_select_branch_pending = False
            renpy.store.vn_select_branch_index = int(selected)
            renpy.store.vn_script_flags["INPUT_SELECT_BRANCH"] = str(int(selected))

    def vn_flow_command(node):
        """Script flow control. Returns (handled, jump label or None).
        [label X]: jump target. [branch X]: jump. [branch X FLAG V]: jump when flag FLAG == V.
        [flag FLAG V]: set a flag. [masterBranch MALE FEMALE]: jump by master gender.
        [input selectBranch]: the next menu records its index (see vn_record_choice)."""
        if node.get("type") != "command":
            return False, None
        name = str(node.get("name") or "").lower()
        args = [str(a) for a in (node.get("args") or [])]
        if name == "label":
            return True, None
        if name == "branch":
            if not args:
                return True, None
            if len(args) >= 3:
                if renpy.store.vn_script_flags.get(args[1]) != args[2]:
                    return True, None
            return True, args[0]
        if name == "flag":
            if len(args) >= 2:
                renpy.store.vn_script_flags[args[0]] = args[1]
            return True, None
        if name == "masterbranch":
            if not args:
                return True, None
            gender = 1 if int(renpy.store.vn_player_gender or 0) else 0
            return True, args[min(gender, len(args) - 1)]
        if name == "input" and args and args[0] == "selectBranch":
            renpy.store.vn_select_branch_pending = True
            return True, None
        if name == "selectionuse":
            # [selectionUse masterMale|masterFemale]: the next menu only exists for that master gender.
            renpy.store.vn_selection_use = args[0] if args else None
            return True, None
        return False, None

    def vn_selection_allowed():
        """Consumes a pending [selectionUse]; False when the next menu belongs to the other gender."""
        cond = renpy.store.vn_selection_use
        renpy.store.vn_selection_use = None
        gender = 1 if int(renpy.store.vn_player_gender or 0) else 0
        if cond == "masterMale":
            return gender == 0
        if cond == "masterFemale":
            return gender == 1
        return True

    def vn_find_label(nodes, label, start):
        """SearchBranchLabel: forward from the current command first, then from the top."""
        order = list(range(start, len(nodes))) + list(range(0, start))
        for i in order:
            n = nodes[i]
            if n.get("type") == "command" and str(n.get("name") or "").lower() == "label":
                if [str(a) for a in (n.get("args") or [])][:1] == [label]:
                    return i
        return None

    def vn_play_nodes(nodes, api, nested=False):
        """Plays nodes in order. A [branch]/[masterBranch] jump whose [label] is not in this list (e.g. a
        [branch] inside a menu option) is returned to the enclosing call, which owns the label."""
        idx = 0
        while idx < len(nodes):
            node = nodes[idx]
            node_type = node.get("type")
            jump = None
            if node_type == "dialogue":
                vn_say(node, api)
            elif node_type == "choice":
                vn_apply_music_flag(get_scene_music_flag(node, api))
                choice_options, next_idx = collect_choice_options(nodes, idx)
                if choice_options and vn_selection_allowed():
                    vn_record_choice(vn_choose(choice_options))
                idx = next_idx - 1
            elif node_type == "choice_block":
                cb_choices = node.get("choices", [])
                cb_texts = [normalize_choice_text(vn_translate_text(c.get("text", ""))) for c in cb_choices]
                if cb_texts and vn_selection_allowed():
                    selected = vn_choose(cb_texts)
                    vn_record_choice(selected)
                    if selected is not None and selected < len(cb_choices):
                        jump = vn_play_nodes(cb_choices[selected].get("nodes", []), api, nested=True)
            else:
                handled, jump = vn_flow_command(node)
                if not handled:
                    flag = get_scene_music_flag(node, api)
                    if flag:
                        vn_apply_music_flag(flag)
                    else:
                        apply_reader_node(node, api)
            if jump:
                target = vn_find_label(nodes, jump, idx)
                if target is not None:
                    idx = target
                elif nested:
                    return jump
                # A missing label at the top level: keep reading in order.
            idx += 1
        return None

    def vn_reset_stage():
        vn_fx_reset()
        renpy.store.current_background_path = None
        renpy.store.current_scene_id = None
        renpy.store.current_chara_defs = {}
        renpy.store.vn_bg = {}
        renpy.store.vn_busy = {}
        renpy.store.vn_mask = None
        renpy.store.vn_wipe = None
        renpy.store.vn_camera = None
        renpy.store.vn_blur = None               # InitSetting: StopGaussianBlur(0); fresh material (and filter)
        renpy.store.vn_back_camera_color = None  # ExitExecuteScript restores the MargeCamera clear
        vn_flash_reset()                         # InitSetting: InitFlashCommand
        renpy.store.vn_shake = None
        renpy.store.vn_msg_shake = None          # ProcessScript/ExitExecuteScript: messageManager.Shake(0,0,0,0)
        renpy.store.vn_msg_shake_pending = []
        renpy.store.vn_pictureframe = None
        renpy.store.vn_sublayers = {}
        renpy.store.vn_substretch_enabled = True
        renpy.store.vn_skip_allowed = True
        renpy.store.vn_unrendered_wait = False
        renpy.store.vn_unrendered_movie = False
        renpy.store.vn_talk_mask_enabled = True
        renpy.store.vn_talk_depth_enabled = True
        renpy.store.vn_talk_mask_name = ""
        renpy.store.vn_talk_index = None
        vn_se_stop_all()
        vn_voice_stop()
        vn_message_off()

    def vn_begin_phase(nodes=None):
        """Each script starts behind the black mask (ScriptManager DEFAULT_FADE_TIME); the script's own
        [fadein] reveals the stage."""
        vn_reset_stage()
        # EndFirstLoadAsset sizes the PictureFrame for this script (isPictureFrameForceChangeSize is static and
        # is not reset here).
        renpy.store.vn_script_full_screen = vn_nodes_enable_full_screen(nodes)
        renpy.store.vn_pictureframe_width = vn_picture_frame_script_width()
        renpy.store.vn_fade = {"from": 1.0, "to": 1.0, "start": vn_now(), "dur": 0.0, "color": "#000000"}
        renpy.store.vn_phase_fade_seen = False
        # Each script's flag list starts with INPUT_SELECT_BRANCH = the static select-branch index.
        renpy.store.vn_script_flags = {"INPUT_SELECT_BRANCH": str(int(renpy.store.vn_select_branch_index or 0))}
        renpy.store.vn_select_branch_pending = False
        renpy.store.vn_selection_use = None
