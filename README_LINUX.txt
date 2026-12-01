Тренировка резонаторов — Linux

ЗАПУСК
    ./Training                   спросит «Tango или EPICS?» (и галка «Только просмотр»)
    ./Training мой_стенд.json    конкретный файл настроек, без вопроса
Папку Training копировать целиком. Python, Tango, EPICS ставить не нужно — всё внутри.
Рядом с программой появятся tango_config.json / epics_config.json (настройки: адрес стенда,
префиксы, имена PV — как их менять, см. SETUP_STAND.txt), папка data (записи .dat и журналы .log),
error.log и crash.log при ошибках.

ЧТО НУЖНО В СИСТЕМЕ
Linux x86_64 с рабочим столом (X11), glibc 2.17 или новее. Для окон Qt нужны библиотеки xcb —
на некоторых системах их нет по умолчанию. Debian / Ubuntu / Astra Linux:
    sudo apt install libxcb-xinerama0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
                     libxcb-render-util0 libxcb-xkb1 libxkbcommon-x11-0
Если окно не открывается, запустите из терминала:  QT_DEBUG_PLUGINS=1 ./Training
— в выводе будет видно, какой библиотеки не хватает.

СЕТЬ
Tango: адрес базы — "tango_host" в tango_config.json.
EPICS (Channel Access): адрес IOC — "epics_ca_addr_list" в epics_config.json;
брандмауэр должен пропускать UDP 5064, 5065.
