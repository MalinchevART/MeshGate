FROM python:3.13-slim

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# pg_dump/pg_restore 16 (като сървъра) за бекъпа по график. Ако складът на PostgreSQL не отговаря, образът пак се
# сглобява — бекъпът тогава свети в „Здраве на системата“ като предупреждение, вместо да спре цялото обновяване.
RUN (apt-get update -qq && apt-get install -y -qq --no-install-recommends postgresql-common ca-certificates \
     && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y >/dev/null \
     && apt-get install -y -qq --no-install-recommends postgresql-client-16 && pg_dump --version) \
    || echo "ВНИМАНИЕ: без pg_dump 16 — бекъпът по график няма да работи"; \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY tools ./tools
COPY tests ./tests
COPY pytest.ini ./pytest.ini

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
