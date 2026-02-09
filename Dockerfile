FROM python:3.13.5

RUN useradd -m -u 1000 user

ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONPATH=/home/user/code

WORKDIR $HOME/code

RUN apt-get update && apt-get install -y --no-install-recommends \
    wget \
    curl \
    ca-certificates \
    fonts-liberation \
    libappindicator3-1 \
    libasound2 \
    libgconf-2-4 \
    libgbm1 \
    libgdk-pixbuf2.0-0 \
    libgtk-3-0 \
    libnss3 \
    libx11-6 \
    libx11-xcb1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libxrender1 \
    libxss1 \
    libxtst6 \
    xdg-utils \
    && rm -rf /var/lib/apt/lists/*


RUN curl -LsSf https://astral.sh/uv/install.sh | sh

COPY --chown=user:user pyproject.toml ./

RUN uv pip install -r pyproject.toml --system

RUN mkdir -p $HOME/code && \
    chown -R user:user $HOME/code

RUN mkdir -p /usr/local/lib/python3.13/site-packages/choreographer/cli && \
    chown -R user:user /usr/local/lib/python3.13/site-packages/choreographer/cli

COPY --chown=user:user app/ ./app/
COPY --chown=user:user .env ./.env
COPY --chown=user:user scripts/ ./scripts/

RUN sed -i 's/\r$//' ./scripts/entrypoint.sh && \
    chmod +x ./scripts/entrypoint.sh
RUN chown -R user:user $HOME

USER user
EXPOSE 80

ENTRYPOINT ["/home/user/code/scripts/entrypoint.sh"]
CMD ["gunicorn", "-w", "2", "-k", "uvicorn.workers.UvicornWorker", "app.main:app", "-b", "0.0.0.0:80"]