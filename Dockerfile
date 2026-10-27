# Hire Standards, online. Render (or any Docker host) builds this from the GitHub repo.
FROM python:3.12-slim

# LaTeX for compiling resumes (pdflatex, xelatex and the common packages and fonts; lualatex is off online).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      texlive-latex-base texlive-latex-recommended texlive-latex-extra \
      texlive-fonts-recommended texlive-xetex lmodern \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py *.html *.js *.css *.json icon.png ./

# HOSTED: accounts are the only lock (no Mac/Wi-Fi check). Data goes to the database at DATABASE_URL
# (set it on the host); without one it falls back to files in DATA_DIR, which only last with a persistent disk.
ENV HOSTED=1 DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python", "server.py"]
