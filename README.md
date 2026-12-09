# Mini IPFS

Файл разбивается на чанки по 256 КиБ (262 144 байта), для каждого вычисляется SHA-256 (CID). Манифест содержит `chunks` (CID чанков по порядку), `size` (размер файла в байтах) и `chunk_size`. CID всего файла — SHA-256 JSON-манифеста. При скачивании файл собирается из чанков в указанном порядке.

## 1. Запуск проекта

Нужны Docker с Docker Compose и Python 3 (для интеграционного скрипта). Все команды выполняются из корня проекта, где находится `compose.yaml`.

```bash
docker compose up -d --build --wait
docker compose ps
```

По умолчанию запускаются две IPFS-ноды, две отдельные базы PostgreSQL и сервис uploader.

| Сервис | Swagger | Назначение |
| --- | --- | --- |
| ipfs-node-1 | [localhost:8001/docs](http://localhost:8001/docs) | Принимает и хранит файлы |
| ipfs-node-2 | [localhost:8002/docs](http://localhost:8002/docs) | Вторая нода, хранит реплики; также принимает файлы |
| uploader | [localhost:8003/docs](http://localhost:8003/docs) | Генерирует изображение и отправляет его на ноду 1 |
| ipfs-node-3 | [localhost:8004/docs](http://localhost:8004/docs) | Дополнительная нода, запускается отдельно |

Посмотреть логи и остановить проект:

```bash
docker compose logs -f ipfs-node-1 ipfs-node-2 uploader
docker compose down
```

`docker compose down` сохраняет данные в Docker volumes. Команда `docker compose --profile extra down -v` удаляет также данные всех баз — использовать только для полного сброса.

## 2. Ручная проверка в Swagger


1. Открыть Swagger [ноды 1](http://localhost:8001/docs), выбрать `PUT /files` и загрузить любой файл (желательно больше 256 КиБ, чтобы увидеть несколько чанков).
2. Ожидается ответ `201` с полями `cid` и `replicated_to`. В списке реплик должен быть `http://ipfs-node-2:8000`. Скопировать `cid` — это CID манифеста, который нужен для скачивания.
3. В Swagger ноды 1 вызвать `GET /manifests/{cid}` с полученным CID. В ответе будет JSON со списком чанков, их размером (`chunk_size`) и размером файла (`size`).
4. Скопировать один CID из массива `chunks` и вызвать `GET /blocks/{cid}` — вернётся отдельный чанк. Здесь нужен CID чанка, а не файла.
5. В Swagger [ноды 2](http://localhost:8002/docs) вызвать `GET /manifests/{cid}` с CID файла и `local=true`. Ответ `200` подтверждает наличие манифеста в собственной базе ноды 2. Так же можно проверить каждый чанк через `GET /blocks/{cid}?local=true`.
6. Остановить ноду 1 (в терминале):

   ```bash
   docker compose stop ipfs-node-1
   ```

7. В Swagger ноды 2 вызвать `GET /files/{cid}` с CID файла, скачать результат через **Download file** и сравнить с оригиналом. Ожидается `200`, даже когда нода 1 выключена. Для проверки совпадения байт в Windows PowerShell можно сравнить SHA-256 двух файлов:

   ```powershell
   Get-FileHash .\original.bin, .\downloaded.bin
   ```

   Подставить реальные пути к файлам; хэши должны совпасть.
8. Вернуть ноду 1 в работу:

   ```bash
   docker compose start ipfs-node-1
   ```

Важно: при загрузке `201` возвращается только после подтверждения полной копии хотя бы одной другой нодой. Если ни одна реплика недоступна, возвращается `503`, но данные остаются локально. Неверный формат CID даёт `400`, отсутствующие данные — `404`.

### Проверка uploader

1. Открыть [Swagger uploader](http://localhost:8003/docs) и выбрать `POST /upload`.
2. Указать `width=512`, `height=512`, `seed=123`, нажать Execute.
3. Сервис сам создаст изображение `generated.ppm` и отправит его на ноду 1. Ожидается `201` с полями `cid`, `filename`, `size`, `replicated_to`.
4. Скопировать CID и скачать изображение через `GET /files/{cid}` на любой из двух нод. Для просмотра можно сохранить файл с расширением `.ppm`.
5. Повторить `POST /upload` с теми же параметрами — CID должен совпасть. Изменить `seed` — CID должен измениться.

### Проверка подключения новой ноды

После загрузки файла и восстановления ноды 1 выполнить:

```bash
docker compose --profile extra up -d --wait ipfs-node-3
```

- В Swagger ноды 2 вызвать `GET /peers`. После фонового обмена в списке должен появиться `http://ipfs-node-3:8000`.
- В [Swagger ноды 3](http://localhost:8004/docs) вызвать `GET /manifests/{cid}` с CID ранее загруженного файла и `local=true`. После синхронизации ожидается `200`. Аналогично проверить чанки, затем скачать файл через `GET /files/{cid}`.

Фоновый цикл запускается при старте ноды и делает паузу в 3 секунды между проходами. Синхронизация может потребовать нескольких проходов. Новая нода узнаёт сеть через стартовый адрес `IPFS_PEER`, а остальные ноды узнают о ней через обмен списками соседей.

## 3. Автоматические тесты

### Pytest

Запуск внутри Docker (после сборки образа):

```bash
docker compose run --rm --no-deps ipfs-node-1 python -m pytest -q
```

Или локально (рекомендуется Python 3.12, как в Dockerfile):

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

В тестах используется память вместо PostgreSQL и имитация HTTP-сети, поэтому для pytest не нужно запускать реальные базы и ноды.

| Файл | Что проверяет |
| --- | --- |
| `tests/test_core.py` | Разбиение на чанки, SHA-256, сборку файла, повреждённые данные, генерацию изображения |
| `tests/test_http.py` | API, репликацию, отсутствие исходной ноды, получение отсутствующих блоков, обнаружение соседей, uploader и Swagger |
| `tests/test_streaming.py` | Потоковое чтение/запись, потребление памяти, порядок репликации, обработку ошибок и скачивание |

### Интеграционный тест с реальными контейнерами

Запускается **на компьютере**, а не внутри контейнера. Использует Docker и стандартную библиотеку Python.

```bash
python scripts/integration.py
```

Скрипт самостоятельно поднимает проект, загружает случайный файл размером 600 000 байт на ноду 1, проверяет локальную копию на ноде 2, останавливает ноду 1 через `docker stop` и скачивает файл с ноды 2. Сравнение выполняется побайтно. Затем перезапускает ноду 2 при выключенной ноде 1, проверяет сохранность данных, восстанавливает ноду 1 и проверяет uploader и Swagger.

Для проверки подключения третьей ноды и синхронизации старых файлов:

```bash
python scripts/integration.py --discovery
```

При успешном завершении выводится `INTEGRATION PASSED`. Контейнеры остаются запущенными. На Windows вместо `python` можно использовать `py`, если так настроен Python.

## 4. Структура проекта

### ipfs_node/ — основное хранилище

| Файл | За что отвечает |
| --- | --- |
| `main.py` | Точка входа FastAPI, HTTP-ручки, валидация CID, запуск фонового цикла |
| `bootstrap.py` | Создаёт сервисы и связывает их между собой (`build_node`) |
| `node.py` | Координирует загрузку файла, поиск соседей и репликацию (`Node`) |
| `content.py` | Сохранение и скачивание файлов, проверка CID, поиск отсутствующих блоков и манифестов на других нодах |
| `core.py` | Чистые функции: чанки, SHA-256, манифест, сборка файла |
| `storage.py` | Работа с PostgreSQL: создание таблиц `blocks`, `manifests`, чтение и запись по CID |
| `replication.py` | Отправка копий соседям и фоновая синхронизация ранее загруженных файлов |
| `peers.py` | Список соседних нод, регистрация и обнаружение новых нод |
| `transport.py` | HTTP-запросы между нодами через httpx |
| `contracts.py` | Интерфейсы (`Protocol`), описывающие методы хранилища и транспорта. Позволяют подменять реализации в тестах |
| `errors.py` | Исключения `MissingData` и `PeerUnavailable` |

### uploader/ — генерация и отправка файлов

| Файл | За что отвечает |
| --- | --- |
| `main.py` | FastAPI, ручки `POST /upload` и `GET /health`, параметры генерации |
| `service.py` | Создаёт временный файл, записывает изображение и передаёт его клиенту |
| `generator.py` | Генерирует изображение PPM построчно |
| `client.py` | Отправляет файл на IPFS-ноду через multipart-запрос `PUT /files` |

`__init__.py` обозначают Python-пакеты. `compose.yaml` описывает контейнеры, порты, переменные окружения и volumes; `Dockerfile` собирает образ; `requirements*.txt` содержат зависимости; `scripts/integration.py` — интеграционный сценарий.

## 5. Как работает код: путь запроса

### Запуск ноды

```text
compose.yaml → Dockerfile → uvicorn
    → ipfs_node/main.py: app_from_env()
    → bootstrap.py: build_node()
    → main.py: create_app() / lifespan()
    → storage.py: initialize() + фоновый поток node.sync_once()
```

`app_from_env()` читает `DATABASE_URL`, `IPFS_SELF_URL`, `IPFS_PEER`. В `bootstrap.py` создаются HTTP-клиент, транспорт, менеджер соседей, сервис контента, сервис репликации и объект `Node`. При старте создаются таблицы PostgreSQL и запускается фоновая синхронизация. Uploader запускается отдельной командой `uvicorn uploader.main:app` и при запросе читает `IPFS_NODE_URL`.

### Загрузка файла — PUT /files

```text
main.py: upload_file()
  → node.py: upload()
      → content.py: store_file()
          → core.py: store_stream() / read_chunks() / calculate_cid()
          → storage.py: put_block() / put_manifest()
      → peers.py: discover()
      → replication.py: replicate()
          → transport.py: send()
              → HTTP PUT на другую ноду
  ← CID манифеста + список подтвердивших реплик
```

Сначала файл сохраняется в своей базе: чанки, затем манифест. Потом нода узнаёт доступные ей адреса соседей и отправляет им блоки через `PUT /internal/blocks/{cid}`, затем манифест через `PUT /internal/manifests/{cid}`. На принимающей ноде запрос попадает в `main.py`, затем в `content.py` (`receive_block()` / `receive_manifest()`) и `storage.py`. Манифест принимается только после проверки всех его чанков.

### Скачивание — GET /files/{cid}

```text
main.py: download_file()
  → content.py: prepare_download()
      → get_manifest() / get_block()
          → storage.py: поиск в своей PostgreSQL
          → если данных нет: transport.py: fetch() → соседняя нода
          → storage.py: сохранение полученных данных
      → core.py: iter_file()
  ← StreamingResponse (чанки по порядку)
```

Перед отправкой ответа `content.py` проверяет наличие и целостность всех чанков. При отсутствии данных локально запрашивает соседей через HTTP (`local=true`, чтобы избежать циклических запросов), проверяет CID и сохраняет полученное у себя. Затем отдаёт файл потоком, не собирая весь файл в оперативной памяти. Ручки `GET /manifests/{cid}` и `GET /blocks/{cid}` обращаются к `content.get_manifest()` и `content.get_block()` напрямую.

### Фоновая синхронизация и новые ноды

```text
main.py: sync_loop()
  → node.py: sync_once()
      → peers.py: discover()
          → transport.py: register() → POST /internal/peers
      → replication.py: sync_once()
          → transport.py: catalog() → GET /internal/manifests
          → content.py: get_manifest() / get_block()
          → storage.py: сохранение недостающих данных
```

Ноды обмениваются адресами соседей и списками CID манифестов. Новая нода подтягивает отсутствующие манифесты вместе с чанками. У каждой ноды своя база PostgreSQL и свой Docker volume, поэтому данные сохраняются после перезапуска.

### Генерация файла — POST /upload

```text
uploader/main.py: generate_and_upload()
  → uploader/service.py: run()
      → uploader/generator.py: iter_image()
      → uploader/client.py: upload()
          → HTTP PUT /files на ipfs-node-1
              → ipfs_node/main.py: upload_file()
              → обычный процесс загрузки и репликации
  ← CID, имя, размер файла и список реплик
```

Генератор пишет изображение во временный файл, клиент отправляет его через HTTP. После отправки временный файл закрывается и удаляется.
