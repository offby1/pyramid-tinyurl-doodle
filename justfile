set quiet := true
set unstable

flavor := "dev"

DJANGO_SECRET_DIRECTORY := config_directory() / "info.teensy.teensy-django"

export AWS_DEFAULT_REGION := "us-west-1"
export DJANGO_SECRET_KEY_FILE := DJANGO_SECRET_DIRECTORY / "django_secret_key"
export DJANGO_SETTINGS_MODULE := env("DJANGO_SETTINGS_MODULE", "project." + flavor + "_settings")
export RECAPTCHA_SECRET_FILE := DJANGO_SECRET_DIRECTORY / "recaptcha_secret"

[private]
default:
    just --list

# Set up the post-checkout hook so that the server knows its git commit hash.
[group('git')]
git-prep:
    PATH=/opt/homebrew/opt/coreutils/libexec/gnubin/:$PATH ln --symbolic --force  {{justfile_directory()}}/git/post-checkout .git/hooks
    git checkout

[group('virtualenv')]
uv-install:
    uv sync

[group('django')]
[private]
all-but-django-prep: uv-install git-prep

# To prevent the password from being hard-coded in this file, be sure to invoke this like
# `DJANGO_SUPERUSER_PASSWORD=SEKRIT just django-superuser`
# `just manage changepassword` if you forget it.

# The `tput` mumbo-jumbo just colors the text green; see https://stackoverflow.com/a/20983251
[group('django')]
[private]
django-superuser: all-but-django-prep makemigrations migrate
    if ! uv run python3 manage.py createsuperuser --no-input --username=$USER --email=eric.hanchrow@gmail.com;  then echo "$(tput setaf 2)'That username is already taken' is OK! ctfo$(tput sgr0)"; fi

[group('django')]
[private]
manage *options: all-but-django-prep ensure-django-secret
    uv run python manage.py {{ options }}

[group('django')]
makemigrations *options: (manage "makemigrations " + options)

[group('django')]
migrate *options: makemigrations (manage "migrate " + options)

# Ensure that our local db holds a complete copy of dynamodb, and vice-versa
[group('teensy')]
sync: django-superuser (manage "sync-ddb-data")

# Run `sync-ddb-data` inside the running django container, so that the SQLite database in that container's Docker volume
# exchanges entries with DynamoDB.  By default this targets the container on this machine (started by `just up`); use
# `just flavor=prod sync-container` to target the container in the `teensy-prod` Docker context.  Afterward, run
# `just sync` to bring the entries down to the SQLite file on this machine.  We look up the container by its compose
# label instead of using `docker compose exec`, because the latter insists that the environment variables behind the
# compose file's secrets be set.
[group('teensy')]
[script('bash')]
sync-container:
    set -euo pipefail

    if [ "{{ flavor }}" = "prod" ]
    then
        export DOCKER_CONTEXT=teensy-prod
    fi
    container=$(docker ps --quiet --filter label=com.docker.compose.service=django)
    if [ -z "$container" ]
    then
        echo "No running django container found in docker context ${DOCKER_CONTEXT:-(current)}" >&2
        exit 1
    fi
    docker exec "$container" /django-project/.venv/bin/python manage.py sync-ddb-data

[private]
collectstatic: all-but-django-prep (manage "collectstatic --no-input")

# Do all preparations, then run.  `just flavor=prod runme` for production.
[group('teensy')]
[script('sh')]
runme *options: git-prep django-superuser test collectstatic
    set -eu

    if [ "{{ flavor }}" = "prod" ]
    then
       uv run gunicorn                                                                                      \
              --access-logfile=-                                                                                \
              --access-logformat '%({x-forwarded-for}i)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s"' \
              --logger-class project.wsgi.TolerableLogger                                                       \
              project.wsgi

    else
       uv run python manage.py runserver 127.0.0.1:8000
    fi

[group('teensy')]
test *options: typecheck django-superuser
    uv run pytest --exitfirst --failed-first --create-db {{ options }}

[group('teensy')]
typecheck *paths: uv-install
    uv run mypy --strict {{ if paths == "" { "app project" } else { paths } }}

#  Nix the virtualenv and most stuff not checked in to git, but leave the database.
clean:
    git clean -dx --interactive --exclude='*.sqlite3'
    -docker compose down --volumes

nuke: clean
    -rm -v *.sqlite3

[private]
django-secret-directory:
    mkdir -vp "{{ DJANGO_SECRET_DIRECTORY }}"

[private]
[script('bash')]
ensure-django-secret: django-secret-directory
    set -euo pipefail
    PATH=/opt/homebrew/opt/coreutils/libexec/gnubin/:$PATH
    touch "{{ DJANGO_SECRET_KEY_FILE }}"
    if [ ! -f "{{ DJANGO_SECRET_KEY_FILE }}" -o $(stat --format=%s "{{ DJANGO_SECRET_KEY_FILE }}") -lt 50 ]
    then
    python3  -c 'import secrets; print(secrets.token_urlsafe(100))' > "{{ DJANGO_SECRET_KEY_FILE }}"
    fi

[group('docker')]
[script('bash')]
up *options: git-prep collectstatic
    set -euo pipefail

    export AWS_ACCESS_KEY_ID=$(uv run python parse-aws-config.py aws_access_key_id)
    export AWS_SECRET_ACCESS_KEY=$(uv run python parse-aws-config.py aws_secret_access_key)
    export DJANGO_SECRET_KEY=$(cat "${DJANGO_SECRET_KEY_FILE}")
    export RECAPTCHA_SECRET=$(cat "${RECAPTCHA_SECRET_FILE}")
    docker compose up --build {{ options }}

[group('docker')]
[script('bash')]
prod *options:
    set -euo pipefail

    export CADDY_HOSTNAME=teensy.info
    export COMPOSE_PROFILES=prod
    export DJANGO_SETTINGS_MODULE=project.prod_settings
    export DOCKER_CONTEXT=teensy-prod

    just up {{ options }} --detach
    docker compose logs django --follow
