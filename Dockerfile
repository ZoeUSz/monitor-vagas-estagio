# Imagem do monitor de vagas.
# Usa Python 3.12 dentro do container, então não importa a versão de Python do servidor
# (o Ubuntu 20.04 da Oracle tem só o 3.8).

FROM python:3.12-slim

# tzdata: para os horários dos registros saírem no fuso de São Paulo.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=America/Sao_Paulo

WORKDIR /app

# Primeiro só as bibliotecas: assim o Docker reaproveita esta etapa quando só o código muda.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Depois o código.
COPY app/ app/
COPY db/ db/
COPY monitor.py .

CMD ["python", "monitor.py"]
