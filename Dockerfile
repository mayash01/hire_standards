# Hire Standards, online. Railway (or any Docker host) builds this from the GitHub repo.
FROM python:3.12-slim

# LaTeX for compiling resumes (pdflatex, xelatex, lualatex and the common packages and fonts).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      texlive-latex-base texlive-latex-recommended texlive-latex-extra \
      texlive-fonts-recommended texlive-xetex texlive-luatex lmodern \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY *.py *.html *.js *.css *.json icon.png ./

# HOSTED: accounts are the only lock (no Mac/Wi-Fi check). DATA_DIR: mount a persistent volume here.
ENV HOSTED=1 DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python", "server.py"]
