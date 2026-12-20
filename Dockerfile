# Imagen del pipeline monitor-dolar.
#
# Construir:  docker build -t monitor-dolar .
# Dejarlo corriendo con la programación del crontab:
#   docker run -d --name monitor-dolar --env-file .env monitor-dolar
# Correr una sola vez, sin cron (reemplaza el CMD):
#   docker run --rm --env-file .env monitor-dolar python -m monitor_dolar

# Imagen base oficial de Python 3.12, variante "slim": Debian mínimo, sin compiladores
# ni herramientas que no usamos. Más liviana y con menos superficie de ataque.
FROM python:3.12-slim

# PYTHONDONTWRITEBYTECODE: no generar archivos .pyc (no sirven en un contenedor).
# PYTHONUNBUFFERED: que los prints y logs salgan al instante en "docker logs".
# PIP_NO_CACHE_DIR: no guardar la caché de pip dentro de la imagen (la achica).
# PIP_ROOT_USER_ACTION: pip advierte al instalar como root; en una imagen es lo normal
# (el contenedor ya está aislado y el programa después corre como "app").
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

# Zona horaria del contenedor: la usan supercronic (para leer el crontab en hora
# argentina) y las fechas del log. La base no cambia: nuestro código guarda en UTC.
ENV TZ=America/Argentina/Buenos_Aires

# Supercronic: un cron pensado para contenedores (https://github.com/aptible/supercronic).
# ADD descarga el binario y --checksum verifica su huella SHA-256 contra la publicada
# en el release oficial: si el archivo fue alterado, el build falla.
# Es el binario para x86_64 (amd64), la arquitectura de la mayoría de los servidores.
ADD --checksum=sha256:e618162b8c48b42027460defcfebf68349011c99c65e263a9965623a035be48f \
    --chmod=755 \
    https://github.com/aptible/supercronic/releases/download/v0.2.52/supercronic-linux-amd64 \
    /usr/local/bin/supercronic

# Carpeta de trabajo dentro del contenedor. Equivale a la raíz del proyecto.
WORKDIR /app

# Primero solo requirements.txt, y después el código. Docker arma la imagen en capas
# y reutiliza las que no cambiaron: si solo editás código, no reinstala dependencias.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY monitor_dolar/ monitor_dolar/
COPY crontab .

# Usuario sin privilegios: si algo saliera mal, el proceso no corre como root.
# Le damos permiso de escritura solo sobre data/ y logs/.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p data logs \
    && chown app:app data logs
USER app

# Comando por defecto: supercronic queda corriendo y lanza el pipeline según el crontab.
# -passthrough-logs: muestra la salida del pipeline tal cual, sin envolverla en el
# formato de log de supercronic (nuestro log ya tiene fecha y nivel).
CMD ["supercronic", "-passthrough-logs", "/app/crontab"]
