# ИИ для очков Ray-Ban Meta

Свой сервер, который принимает фото и видео с очков и отвечает на голосовые вопросы.
Сами очки в интернет не выходят, поэтому связь идёт через iPhone:

```
очки ──Meta AI──> галерея iPhone ──Быстрые команды──> этот сервер ──> модель ИИ
```

- `server/`: сервер для VPS.
- [`docs/iphone.md`](docs/iphone.md): две быстрые команды для iPhone, выгрузка снимков и голосовые вопросы.

## Запуск на VPS

Нужны Docker с Compose, домен, который указывает на VPS, и открытые порты 80 и 443. По умолчанию
настройки рассчитаны на [Yandex AI Studio](https://aistudio.yandex.ru): нужны идентификатор каталога
и API-ключ сервисного аккаунта с ролью `ai.languageModels.user`.

```bash
git clone https://github.com/artn95/rayban && cd rayban/server
cp .env.example .env      # впишите домен, API_TOKEN и доступ к модели
docker compose up -d --build
curl https://ВАШ-ДОМЕН/health
```

Репозиторий публичный: файл `.env` с ключами в него не добавляйте (он уже в `.gitignore`).

Фото и видео лежат в томе `media`, в папках `media/год/месяц/день` (дата по UTC). Резервных копий
сервер не делает. Когда на диске остаётся меньше 10 ГБ (`MIN_FREE_GB`), новые файлы не принимаются.

Без `AI_API_KEY` сервер только хранит файлы, ключ можно добавить позже. Подойдёт любая модель с OpenAI-совместимым Chat Completions API, меняются только переменные `AI_*`.
Чтобы отвечать на вопросы по фото, модель должна принимать изображения. В интернет помощник не
ходит, поэтому погоду и новости он не знает.

## API

Все запросы, кроме `/health`, требуют заголовок `Authorization: Bearer <API_TOKEN>`.

| Запрос | Что делает |
|---|---|
| `POST /v1/media` | Форма: `file` и необязательное `captured_at` (время съёмки с часовым поясом). Повторная отправка того же файла копий не создаёт |
| `GET /v1/media?limit=&offset=` | Список файлов, новые первыми |
| `GET /v1/media/{sha256}` | Скачивает файл |
| `POST /v1/ask` | Форма: `question`, необязательные `image` (JPEG, PNG или WebP до 5 МБ) и `conversation_id`. Возвращает `answer` и `conversation_id` |

```bash
curl -H "Authorization: Bearer $API_TOKEN" -F "file=@photo.jpg" https://ВАШ-ДОМЕН/v1/media
curl -H "Authorization: Bearer $API_TOKEN" -F "question=Что на фото?" -F "image=@photo.jpg" \
  https://ВАШ-ДОМЕН/v1/ask
```

В пределах одного `conversation_id` помощник помнит последние 10 вопросов и ответов. Фото из
вопросов на сервере не сохраняются.

## Тесты

```bash
cd server
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```
