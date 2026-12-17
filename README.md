# Волна — веб-чат для локальной LLM

Streamlit показывает ответ по мере генерации. FastAPI передаёт фрагменты через SSE, Ollama запускает модель, а SQLite хранит диалоги. В интерфейсе можно менять модель, системный промпт и параметры генерации.

## Архитектура проекта

```text
                   ПОЛЬЗОВАТЕЛЬ
                         │
                         ▼
           ┌───────────────────────────┐
           │          Браузер          │
           │      localhost:8501       │
           └─────────────┬─────────────┘
                         │
                         ▼
           ┌───────────────────────────┐
           │         STREAMLIT         │
           │         Фронтенд          │
           │                           │
           │  • Интерфейс чата         │
           │  • Настройки генерации    │
           │  • Выбор модели           │
           │  • История диалогов       │
           └─────────────┬─────────────┘
                         │
                 HTTP / JSON / SSE
                       httpx
                         │
                         ▼
           ┌───────────────────────────┐
           │          FASTAPI          │
           │      localhost:8000       │
           │                           │
           │  • Обработка запросов     │
           │  • Валидация данных       │
           │  • Формирование контекста │
           │  • Управление диалогами   │
           │  • Стриминг ответов       │
           └──────┬─────────────┬──────┘
                  │             │
             SQLAlchemy       httpx
                  │             │
                  ▼             ▼
       ┌──────────────┐ ┌──────────────────┐
       │    SQLite    │ │      Ollama      │
       │              │ │    порт 11434    │
       │ conversation │ │                  │
       │   message    │ │   Qwen2.5 1.5B   │
       │              │ │    Qwen3 30B     │
       └──────────────┘ └────────┬─────────┘
                                 │
                                 ▼
                             CPU / GPU
```

## Быстрый старт

Понадобятся Git и работающий Docker с Compose. Если их ещё нет, начните с [установки](#install). Python, Ollama и библиотеки уже входят в контейнеры.

Откройте PowerShell или терминал и скачайте проект один раз.

```sh
git clone --branch main https://github.com/MrAnton07/volna-local-chat.git
cd volna-local-chat
```

**Windows, Linux и Mac на Intel или AMD** — запустите готовый [образ приложения](https://hub.docker.com/r/mranton455/volna-local-chat) для Linux AMD64.

```sh
docker compose up -d --no-build --wait
```

**Mac с Apple Silicon (M1 и новее) и Linux ARM64** — вместо предыдущей команды выполните этот блок. Он собирает общий образ API и интерфейса под архитектуру компьютера.

```sh
export VOLNA_IMAGE=volna-local:arm64
docker compose build api
docker compose pull llm
docker compose up -d --no-build --pull never --wait
```

При первом запуске нужен интернет. Docker скачает образы, а Ollama загрузит Qwen2.5 1.5B (около 1 ГБ). Дождитесь завершения команды. Обычный запуск использует процессор.

1. Откройте [чат](http://127.0.0.1:8501) и отправьте сообщение. Дождитесь ответа.
2. Откройте [список диалогов](http://127.0.0.1:8000/conversations) и скопируйте значение `id` без кавычек.
3. В [Swagger UI](http://127.0.0.1:8000/docs) раскройте **GET /conversations/{id}**, нажмите **Try it out**, вставьте ID и нажмите **Execute**. В **Response body** появятся настройки диалога и сообщения.

<a id="install"></a>
## Установка зависимостей

Выберите свою ОС. Если Docker уже установлен, проверьте его командами `docker version` и `docker compose version`. Первая должна показать и Client, и Server.

### Windows 11

Нажмите **Win + X → Терминал (Администратор)** и откройте PowerShell. Для [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) с WSL 2 нужна включённая аппаратная виртуализация.

```powershell
winget install -e --id Git.Git
wsl --install --no-distribution
```

Если WSL уже установлен, достаточно `wsl --update`. Если Windows запросит перезагрузку, сохраните работу, перезагрузитесь и снова откройте PowerShell.

```powershell
wsl --update
winget install -e --id Docker.DockerDesktop
```

Запустите **Docker Desktop** из меню «Пуск». Завершите первоначальную настройку с WSL 2 и дождитесь запуска движка Linux. Откройте новое окно PowerShell через **Win + R → powershell → Enter** и вернитесь к [быстрому старту](#быстрый-старт).

### macOS

Нажмите **⌘ + пробел**, введите **Terminal** и нажмите **Enter**. Установите инструменты разработчика с Git, если их ещё нет. Дождитесь окончания установки.

```sh
xcode-select --install
```

Если команды `brew` ещё нет, установите [Homebrew](https://brew.sh/) и выполните команды из раздела **Next steps** в конце установки.

```sh
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Установите и откройте [Docker Desktop](https://formulae.brew.sh/cask/docker-desktop).

```sh
brew install --cask docker-desktop
open -a Docker
uname -m
```

Завершите настройку Docker Desktop. В [быстром старте](#быстрый-старт) для `arm64` выберите Apple Silicon, для `x86_64` — Intel.

### Linux (Ubuntu 24.04 LTS или Debian 13)

Откройте терминал (**Ctrl + Alt + T** в Ubuntu). Для чистой системы используйте официальный репозиторий Docker. Если уже установлены системные пакеты Docker, сначала проверьте инструкции для [Ubuntu](https://docs.docker.com/engine/install/ubuntu/) или [Debian](https://docs.docker.com/engine/install/debian/). Для других дистрибутивов выберите [свою ОС](https://docs.docker.com/engine/install/).

```sh
sudo apt update
sudo apt install -y git ca-certificates curl
. /etc/os-release
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker compose version
```

Вернитесь к [быстрому старту](#быстрый-старт). Если для Docker нужен root, добавляйте `sudo` перед каждой командой `docker`. На ARM используйте `sudo --preserve-env=VOLNA_IMAGE docker compose ...`. Git запускайте от обычного пользователя.

## Управление проектом

Выполняйте команды из папки `volna-local-chat`. После остановки достаточно запустить имеющиеся контейнеры.

```sh
docker compose ps
docker compose stop
docker compose start
```

История хранится в томе `volna_history` в файле `/data/chat.db` контейнера API, модели — в `volna_models`. При запуске через `run.cmd` используется отдельная история. Команда `docker compose down` удаляет контейнеры, сохраняя тома. **Добавление флага `-v` удалит и историю, и модели.** После `down` повторите запуск из первого раздела. На ARM в новом терминале снова задайте `VOLNA_IMAGE`.

### NVIDIA (по желанию)

Для Windows с [Docker Desktop и WSL 2](https://docs.docker.com/desktop/features/gpu/) или Linux с [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) и подходящим драйвером используйте GPU-конфигурацию вместо обычного запуска на AMD64.

```sh
docker compose -f docker-compose.yml -f compose.gpu.yaml up -d --no-build --wait
```

Отправьте вопрос и сразу выполните `docker compose exec llm ollama ps`. В столбце **PROCESSOR** видно, используется ли GPU.

### Если чат не открывается

- Проверьте `docker compose ps -a`. Ожидаются три сервиса со статусом `healthy` — `llm`, `api` и `ui`.
- Проверьте загрузку модели командой `docker compose logs --tail 50 llm`. Для остальных сервисов выполните `docker compose logs --tail 50 api ui`.
- Если заняты порты 8000 или 8501, остановите ранее запущенный чат. Для локального запуска Windows выполните `.\stop.cmd` в его папке. Запускайте Compose из одной копии проекта.
- Если Docker сообщает об отсутствии соединения с движком, запустите Docker Desktop или службу Docker в Linux.

## Запуск без клонирования репозитория (Windows, PowerShell)

На Windows x64 с запущенным Docker Desktop можно обойтись без Git. С GitHub понадобятся только два файла Compose и скрипт запуска Ollama. Код API и интерфейса уже есть в [образе на Docker Hub](https://hub.docker.com/r/mranton455/volna-local-chat).

**1. Скачайте три файла.** Откройте PowerShell в папке, где хотите создать каталог проекта.

```powershell
mkdir volna-docker
cd volna-docker
mkdir docker
$base = "https://raw.githubusercontent.com/MrAnton07/volna-local-chat/main"
curl.exe -fL "$base/docker-compose.yml" -o docker-compose.yml
curl.exe -fL "$base/compose.gpu.yaml" -o compose.gpu.yaml
curl.exe -fL "$base/docker/serve.sh" -o docker/serve.sh
```

**2. Выберите версию образа.** По умолчанию Compose использует `2.0.1` и сам скачает её при отсутствии. Если нужна именно версия с тегом `latest`, выполните обе команды в том же окне PowerShell.

```powershell
$env:VOLNA_IMAGE = "mranton455/volna-local-chat:latest"
docker pull $env:VOLNA_IMAGE
```

Теги `latest` и `2.0.1` могут указывать на разные образы. Переменная действует в текущем окне PowerShell. Если хотите использовать `latest` при следующем `up` в новом окне, снова задайте её.

**3. Запустите один из двух вариантов** из папки `volna-docker`. Флаг `--no-build` нужен, поскольку в папке нет исходников и Dockerfile.

**Вариант для NVIDIA с настроенным WSL 2**

```powershell
docker compose -f docker-compose.yml -f compose.gpu.yaml up -d --no-build --wait
```

**Вариант для процессора**

```powershell
docker compose up -d --no-build --wait
```

Дождитесь загрузки модели и откройте [чат](http://127.0.0.1:8501) или [Swagger UI](http://127.0.0.1:8000/docs). Если вы уже запускали проект из клона, используйте одну папку для управления контейнерами. Обе конфигурации используют одно имя проекта `volna` и общие тома.
