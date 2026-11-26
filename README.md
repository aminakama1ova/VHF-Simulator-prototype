# MB-VHF-DSC — учебный симулятор УКВ DSC (Marine Bolashak)

Первый прототип: сервер + интерфейс радиостанции. Эфир не используется.

## Запуск (Windows / macOS / Linux)

1. Установите Python 3.10+ (python.org). На Windows отметьте «Add Python to PATH».
2. Откройте терминал в этой папке и выполните:

```
python -m venv .venv
.venv\Scripts\activate        (Windows)
source .venv/bin/activate     (macOS / Linux)
pip install -r requirements.txt
uvicorn main:app --reload
```

3. Откройте в браузере: http://localhost:8000

Проверка сервера: http://localhost:8000/api/health
Журнал событий: http://localhost:8000/api/events

## Доступ с других компьютеров в локальной сети

```
uvicorn main:app --host 0.0.0.0 --port 8000
```

Затем на другом компьютере: http://АДРЕС_ЭТОГО_КОМПЬЮТЕРА:8000
Микрофон по адресу, отличному от localhost, потребует HTTPS (будет позже).

## Структура

- `main.py` — сервер (раздаёт интерфейс, принимает события, пишет в SQLite `journal.db`)
- `static/index.html` — разметка интерфейса
- `static/style.css` — дизайн (цвета — переменные в начале файла)
- `static/app.js` — логика панели; каждое событие журнала отправляется на `/api/event`

## Как поменять дизайн

Цвета, шрифты и размеры задаются в `static/style.css`, блок `:root` в начале. Меняйте значения и обновляйте страницу (F5). Логика в `app.js` при этом не затрагивается.
