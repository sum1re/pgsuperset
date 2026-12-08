# syntax=docker/dockerfile:1
#
# Custom Superset image layered on top of upstream's `lean` target built with
# BUILD_TRANSLATIONS=true. Retains only the requested locales (plus `en`),
# installs requested Python database drivers, and ships a default
# superset_config.py wired to SUPERSET_LANGUAGES.

ARG BASE_IMAGE=superset-lean
FROM ${BASE_IMAGE}

ARG LANGUAGES="zh en"
ARG DB_DRIVERS="psycopg2-binary"

ENV SUPERSET_LANGUAGES="${LANGUAGES}"

USER root

# Keep only requested translation directories (always retaining `en` and top-level Python files)
RUN set -eu; \
    keep_langs="$(printf '%s\n' "${LANGUAGES}" | tr ',' ' ')"; \
    for entry in /app/superset/translations/*; do \
        [ -d "${entry}" ] || continue; \
        lang="$(basename "${entry}")"; \
        if [ "${lang}" = "en" ]; then \
            continue; \
        fi; \
        keep=0; \
        for wanted in ${keep_langs}; do \
            if [ "${lang}" = "${wanted}" ]; then \
                keep=1; \
                break; \
            fi; \
        done; \
        if [ "${keep}" -eq 0 ]; then \
            rm -rf "${entry}"; \
        fi; \
    done; \
    find /app/superset/translations -name '*.po' -delete

# Install requested database drivers into Superset's virtual environment
RUN --mount=type=cache,target=/app/superset_home/.cache/uv \
    set -eu; \
    drivers="$(printf '%s\n' "${DB_DRIVERS}" | tr ',' ' ' | xargs)"; \
    if [ -n "${drivers}" ]; then \
        if [ -x /app/docker/pip-install.sh ]; then \
            /app/docker/pip-install.sh --requires-build-essential ${drivers}; \
        elif command -v uv >/dev/null 2>&1; then \
            uv pip install ${drivers}; \
        else \
            pip install --no-cache-dir ${drivers}; \
        fi; \
    fi

# Default configuration enabling requested languages (override via mount or SUPERSET_CONFIG_PATH)
COPY --chown=superset:superset --chmod=644 superset_config.py /app/pythonpath/superset_config.py

USER superset

# Verify default config loads cleanly and requested translations are compiled
RUN set -eu; \
    python -c "import superset_config; assert 'en' in superset_config.LANGUAGES, superset_config.LANGUAGES; print('Enabled LANGUAGES:', list(superset_config.LANGUAGES))"; \
    for lang in $(printf '%s\n' "${LANGUAGES}" | tr ',' ' '); do \
        [ -z "${lang}" ] && continue; \
        [ "${lang}" = "en" ] && continue; \
        test -d "/app/superset/translations/${lang}/LC_MESSAGES" || { echo "Missing translation dir for ${lang}" >&2; exit 1; }; \
        test -f "/app/superset/translations/${lang}/LC_MESSAGES/messages.mo" || { echo "Missing messages.mo for ${lang}" >&2; exit 1; }; \
        test -f "/app/superset/translations/${lang}/LC_MESSAGES/messages.json" || { echo "Missing messages.json for ${lang}" >&2; exit 1; }; \
    done
