from __future__ import annotations

import atexit
import logging
import os
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, List

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from iptv_downloader import IPTVDownloader


LOG_FILE = Path("logs/app.log")


def configure_logging() -> logging.Logger:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )

    logger = logging.getLogger("iptv.web")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)

    logging.getLogger("werkzeug").setLevel(logging.INFO)
    logger.info("Logger configurado | arquivo=%s", LOG_FILE)
    return logger


LOGGER = configure_logging()

app = Flask(__name__, template_folder="tamplates", static_folder="static")
app.config["JSON_AS_ASCII"] = False

downloader = IPTVDownloader(
    base_dir="downloads",
    servers_file="servers.json",
    logger=logging.getLogger("iptv.downloader"),
)
atexit.register(downloader.shutdown)


@app.context_processor
def inject_global_context() -> Dict[str, Any]:
    return {"status": downloader.get_status()}


@app.before_request
def trace_request() -> None:
    if request.path.startswith("/static"):
        return
    if request.path.startswith("/api"):
        LOGGER.info("HTTP %s %s", request.method, request.full_path.rstrip("?"))


def ok(payload: Dict[str, Any], status_code: int = 200):
    return jsonify({"success": True, **payload}), status_code


def fail(message: str, status_code: int = 400):
    return jsonify({"success": False, "message": message}), status_code


def tail_file(path: Path, limit: int = 100) -> List[str]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", errors="replace") as file_handle:
        lines = deque(file_handle, maxlen=limit)
    return [line.rstrip("\n") for line in lines]


@app.route("/")
def index():
    return render_template(
        "index.html",
        servers=downloader.get_saved_servers(),
    )


@app.route("/movies")
def movies():
    if not downloader.is_connected:
        return render_template(
            "error.html",
            message="Você precisa conectar em um servidor antes de listar filmes.",
            action_url="/",
            action_label="Conectar servidor",
        )
    return render_template(
        "movies.html",
        categories=downloader.get_categories("vod"),
    )


@app.route("/series")
def series():
    if not downloader.is_connected:
        return render_template(
            "error.html",
            message="Você precisa conectar em um servidor antes de listar séries.",
            action_url="/",
            action_label="Conectar servidor",
        )
    return render_template(
        "series.html",
        categories=downloader.get_categories("series"),
    )


@app.route("/downloads")
def downloads():
    return render_template("downloads.html")


@app.route("/login")
def login():
    return render_template("login.html")


@app.route("/api/status")
def api_status():
    return ok({"status": downloader.get_status()})


@app.route("/api/servers")
def api_servers():
    return ok({"servers": downloader.get_saved_servers()})


@app.route("/api/connect", methods=["POST"])
def api_connect():
    payload = request.get_json(silent=True) or {}

    if payload.get("server_name") and payload.get("use_saved", True):
        server_name = str(payload.get("server_name", "")).strip()
        success, message = downloader.connect_saved_server(server_name)
    else:
        server_name = str(payload.get("name", "")).strip() or "Servidor"
        url = str(payload.get("url", "")).strip()
        username = str(payload.get("username", "")).strip()
        password = str(payload.get("password", "")).strip()
        proxy = str(payload.get("proxy", "")).strip()
        save_server = bool(payload.get("save_server", True))

        if not url or not username or not password:
            return fail("URL, usuário e senha são obrigatórios.")

        success, message = downloader.connect_to_server(
            name=server_name,
            url=url,
            username=username,
            password=password,
            proxy=proxy,
            save_server=save_server,
        )

    LOGGER.info("Resultado conexão | success=%s | message=%s", success, message)
    if not success:
        return fail(message)
    return ok({"message": message, "status": downloader.get_status()})


@app.route("/api/disconnect", methods=["POST"])
def api_disconnect():
    downloader.disconnect()
    return ok({"message": "Conexão removida.", "status": downloader.get_status()})


@app.route("/api/servers/delete", methods=["POST"])
def api_delete_server():
    payload = request.get_json(silent=True) or {}
    server_name = str(payload.get("server_name", "")).strip()
    if not server_name:
        return fail("Informe o nome do servidor.")
    deleted = downloader.delete_server(server_name)
    if not deleted:
        return fail("Servidor não encontrado.", 404)
    return ok({"message": f"Servidor '{server_name}' removido."})


@app.route("/api/movies")
def api_movies():
    if not downloader.is_connected:
        return fail("Servidor não conectado.", 400)
    category_id = request.args.get("category_id")
    search = request.args.get("search")
    movies = downloader.get_vod_list(category_id=category_id, search=search)
    return ok({"movies": movies, "count": len(movies)})


@app.route("/api/series")
def api_series():
    if not downloader.is_connected:
        return fail("Servidor não conectado.", 400)
    category_id = request.args.get("category_id")
    search = request.args.get("search")
    series = downloader.get_series_list(category_id=category_id, search=search)
    return ok({"series": series, "count": len(series)})


@app.route("/api/series/<series_id>/details")
def api_series_details(series_id: str):
    if not downloader.is_connected:
        return fail("Servidor não conectado.", 400)
    details = downloader.get_series_details(series_id)
    if not details:
        return fail("Não foi possível carregar os detalhes da série.", 404)
    return ok({"details": details})


@app.route("/api/download/movie", methods=["POST"])
def api_download_movie():
    payload = request.get_json(silent=True) or {}
    movie = payload.get("movie")
    if not isinstance(movie, dict):
        return fail("Payload inválido para download de filme.")
    try:
        task_id = downloader.download_movie(movie)
        return ok({"task_id": task_id, "message": "Download enfileirado."})
    except Exception as error:  # noqa: BLE001
        LOGGER.exception("Falha ao enfileirar filme")
        return fail(str(error), 400)


@app.route("/api/download/episode", methods=["POST"])
def api_download_episode():
    payload = request.get_json(silent=True) or {}
    series_info = payload.get("series")
    episode = payload.get("episode")
    season = payload.get("season")

    if not isinstance(series_info, dict) or not isinstance(episode, dict):
        return fail("Payload inválido para download de episódio.")

    season_num = int(season) if str(season).isdigit() else 0
    if season_num <= 0:
        return fail("Número da temporada inválido.")

    try:
        task_id = downloader.download_series_episode(series_info, season_num, episode)
        return ok({"task_id": task_id, "message": "Download de episódio enfileirado."})
    except Exception as error:  # noqa: BLE001
        LOGGER.exception("Falha ao enfileirar episódio")
        return fail(str(error), 400)


@app.route("/api/download/season", methods=["POST"])
def api_download_season():
    payload = request.get_json(silent=True) or {}
    series_info = payload.get("series")
    episodes = payload.get("episodes")
    season = payload.get("season")

    if not isinstance(series_info, dict) or not isinstance(episodes, list):
        return fail("Payload inválido para download da temporada.")

    season_num = int(season) if str(season).isdigit() else 0
    if season_num <= 0:
        return fail("Número da temporada inválido.")

    task_ids = downloader.download_full_season(series_info, season_num, episodes)
    if not task_ids:
        return fail("Nenhum episódio foi adicionado à fila.")
    return ok(
        {
            "task_ids": task_ids,
            "message": f"{len(task_ids)} episódios adicionados à fila.",
        }
    )


@app.route("/api/downloads")
def api_downloads():
    tasks = downloader.get_download_tasks()
    active = len([item for item in tasks if item["status"] in {"pending", "downloading"}])
    finished = len(tasks) - active
    return ok({"tasks": tasks, "summary": {"active": active, "finished": finished}})


@app.route("/api/downloads/cancel", methods=["POST"])
def api_cancel_download():
    payload = request.get_json(silent=True) or {}
    task_id = str(payload.get("task_id", "")).strip()
    if not task_id:
        return fail("Informe o task_id.")
    success, message = downloader.cancel_download(task_id)
    if not success:
        return fail(message, 400)
    return ok({"message": message})


@app.route("/api/logs")
def api_logs():
    limit = request.args.get("limit", default=80, type=int)
    if limit < 10:
        limit = 10
    if limit > 400:
        limit = 400
    return ok({"lines": tail_file(LOG_FILE, limit=limit), "file": str(LOG_FILE)})


@app.errorhandler(404)
def not_found(_error):
    if request.path.startswith("/api"):
        return fail("Endpoint não encontrado.", 404)
    return (
        render_template(
            "error.html",
            message="Página não encontrada.",
            action_url="/",
            action_label="Voltar ao início",
        ),
        404,
    )


@app.errorhandler(Exception)
def handle_unexpected_error(error):  # noqa: ANN001
    if isinstance(error, HTTPException):
        return error
    LOGGER.exception("Erro não tratado")
    if request.path.startswith("/api"):
        return fail("Erro interno no servidor.", 500)
    return (
        render_template(
            "error.html",
            message="Erro interno no servidor. Consulte a tela de logs.",
            action_url="/downloads",
            action_label="Abrir painel de downloads/logs",
        ),
        500,
    )


if __name__ == "__main__":
    Path("downloads/filmes").mkdir(parents=True, exist_ok=True)
    Path("downloads/series").mkdir(parents=True, exist_ok=True)
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    LOGGER.info("Aplicação iniciada | bind=%s:%s", host, port)
    app.run(host=host, port=port, debug=False)
