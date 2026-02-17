from __future__ import annotations

import json
import logging
import queue
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests


@dataclass
class DownloadTask:
    task_id: str
    name: str
    filepath: str
    url: str
    task_type: str
    proxies: Optional[Dict[str, str]] = None
    status: str = "pending"
    progress: float = 0.0
    downloaded: int = 0
    total_size: int = 0
    speed: float = 0.0
    created_at: datetime = field(default_factory=datetime.now)
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    error_message: Optional[str] = None
    cancel_requested: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.task_id,
            "name": self.name,
            "filepath": self.filepath,
            "type": self.task_type,
            "status": self.status,
            "progress": round(self.progress, 2),
            "downloaded": self.downloaded,
            "total_size": self.total_size,
            "speed": round(self.speed, 2),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "error_message": self.error_message,
            "cancel_requested": self.cancel_requested,
        }


class IPTVDownloader:
    """
    Camada de serviço para integração com API IPTV player_api.php e downloads.
    """

    def __init__(
        self,
        base_dir: str = "downloads",
        servers_file: str = "servers.json",
        request_timeout: int = 30,
        worker_count: int = 2,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.log = logger or logging.getLogger("iptv.downloader")
        self.request_timeout = request_timeout
        self.worker_count = max(worker_count, 1)

        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0.0.0 Safari/537.36"
                )
            }
        )

        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        (self.base_dir / "filmes").mkdir(parents=True, exist_ok=True)
        (self.base_dir / "series").mkdir(parents=True, exist_ok=True)

        self.servers_file = Path(servers_file)
        self.clean_filename_regex = re.compile(r'[<>:"/\\|?*]')

        self.state_lock = threading.RLock()
        self.task_lock = threading.RLock()

        self.server_url: Optional[str] = None
        self.username: Optional[str] = None
        self.password: Optional[str] = None
        self.current_server_name: Optional[str] = None
        self.proxies: Optional[Dict[str, str]] = None

        self.servers = self._load_servers()

        self.download_tasks: Dict[str, DownloadTask] = {}
        self.download_queue: queue.Queue[Optional[str]] = queue.Queue()
        self.stop_event = threading.Event()
        self.workers: List[threading.Thread] = []

        for idx in range(self.worker_count):
            worker = threading.Thread(
                target=self._process_download_queue,
                name=f"download-worker-{idx + 1}",
                daemon=True,
            )
            worker.start()
            self.workers.append(worker)

        self.log.info(
            "IPTVDownloader iniciado | base_dir=%s | workers=%s",
            self.base_dir,
            self.worker_count,
        )

    def _load_servers(self) -> Dict[str, Dict[str, str]]:
        if self.servers_file.exists():
            try:
                with open(self.servers_file, "r", encoding="utf-8") as file_handle:
                    payload = json.load(file_handle)
                if isinstance(payload, dict):
                    self.log.info(
                        "Servidores carregados com sucesso | total=%s", len(payload)
                    )
                    return payload
                self.log.warning("Formato inesperado em servers.json. Reiniciando lista.")
            except (json.JSONDecodeError, OSError):
                self.log.exception("Falha ao carregar arquivo de servidores")
        return {}

    def _save_servers(self) -> None:
        try:
            with open(self.servers_file, "w", encoding="utf-8") as file_handle:
                json.dump(self.servers, file_handle, indent=2, ensure_ascii=False)
            self.log.info("Servidores salvos | total=%s", len(self.servers))
        except OSError:
            self.log.exception("Falha ao salvar arquivo de servidores")

    def _build_proxies(self, proxy_str: Optional[str]) -> Optional[Dict[str, str]]:
        if not proxy_str:
            return None
        cleaned = proxy_str.strip()
        if not cleaned:
            return None
        if not cleaned.startswith(("http://", "https://")):
            cleaned = f"http://{cleaned}"
        return {"http": cleaned, "https": cleaned}

    def _make_api_request(
        self,
        params: Dict[str, Any],
        url: Optional[str] = None,
        user: Optional[str] = None,
        pwd: Optional[str] = None,
        proxies: Optional[Dict[str, str]] = None,
    ) -> Optional[Any]:
        with self.state_lock:
            api_url_base = (url or self.server_url or "").rstrip("/")
            username = user or self.username
            password = pwd or self.password
            request_proxies = proxies if proxies is not None else self.proxies

        if not api_url_base or not username or not password:
            self.log.warning("Detalhes de conexão ausentes para requisição API")
            return None

        api_url = f"{api_url_base}/player_api.php"
        full_params = {"username": username, "password": password, **params}

        try:
            action = params.get("action", "auth")
            self.log.info("API request | action=%s | server=%s", action, api_url_base)
            response = self.session.get(
                api_url,
                params=full_params,
                timeout=self.request_timeout,
                proxies=request_proxies,
            )
            response.raise_for_status()
            if not response.text:
                return {}
            return response.json()
        except requests.exceptions.ProxyError:
            self.log.exception("Erro de proxy durante request API")
        except requests.exceptions.RequestException:
            self.log.exception("Erro de rede durante request API")
        except json.JSONDecodeError:
            sample = (response.text[:200] if "response" in locals() else "").strip()
            self.log.error("Resposta JSON inválida da API | sample=%s", sample)
        return None

    def _clean_filename(self, filename: str) -> str:
        cleaned = self.clean_filename_regex.sub(" ", filename or "").strip()
        return cleaned or "sem_nome"

    def _safe_int(self, value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    @property
    def is_connected(self) -> bool:
        with self.state_lock:
            return bool(self.current_server_name and self.server_url)

    def get_status(self) -> Dict[str, Any]:
        with self.state_lock:
            return {
                "connected": self.is_connected,
                "server_name": self.current_server_name,
                "server_url": self.server_url,
            }

    def connect_to_server(
        self,
        name: str,
        url: str,
        username: str,
        password: str,
        proxy: str = "",
        save_server: bool = True,
    ) -> tuple[bool, str]:
        name = name.strip() if name else "Servidor"
        url = (url or "").strip().rstrip("/")
        username = (username or "").strip()
        password = (password or "").strip()

        if not url or not username or not password:
            return False, "URL, usuário e senha são obrigatórios."

        proxies = self._build_proxies(proxy)
        self.log.info("Testando conexão | servidor=%s | url=%s", name, url)
        response = self._make_api_request({}, url=url, user=username, pwd=password, proxies=proxies)

        auth_value = None
        if isinstance(response, dict):
            auth_value = response.get("user_info", {}).get("auth", 0)
        authenticated = str(auth_value) == "1"

        if not authenticated:
            self.log.warning("Falha na autenticação | servidor=%s | url=%s", name, url)
            return False, "Falha na autenticação. Verifique usuário/senha ou proxy."

        with self.state_lock:
            self.server_url = url
            self.username = username
            self.password = password
            self.current_server_name = name
            self.proxies = proxies

            if save_server:
                self.servers[name] = {
                    "url": url,
                    "username": username,
                    "password": password,
                    "proxy": proxy or "",
                }
                self._save_servers()

        self.log.info("Conectado com sucesso | servidor=%s", name)
        return True, f"Conectado ao servidor '{name}'."

    def connect_saved_server(self, server_name: str) -> tuple[bool, str]:
        with self.state_lock:
            server_data = self.servers.get(server_name)
        if not server_data:
            return False, "Servidor salvo não encontrado."
        return self.connect_to_server(
            name=server_name,
            url=server_data.get("url", ""),
            username=server_data.get("username", ""),
            password=server_data.get("password", ""),
            proxy=server_data.get("proxy", ""),
            save_server=False,
        )

    def disconnect(self) -> None:
        with self.state_lock:
            self.server_url = None
            self.username = None
            self.password = None
            self.current_server_name = None
            self.proxies = None
        self.log.info("Conexão removida")

    def get_saved_servers(self) -> List[Dict[str, Any]]:
        with self.state_lock:
            rows = []
            for name, payload in self.servers.items():
                rows.append(
                    {
                        "name": name,
                        "url": payload.get("url", ""),
                        "username": payload.get("username", ""),
                        "has_proxy": bool(payload.get("proxy")),
                    }
                )
        rows.sort(key=lambda item: item["name"].lower())
        return rows

    def delete_server(self, server_name: str) -> bool:
        with self.state_lock:
            if server_name not in self.servers:
                return False
            del self.servers[server_name]
            self._save_servers()
            if self.current_server_name == server_name:
                self.disconnect()
        self.log.info("Servidor removido | servidor=%s", server_name)
        return True

    def _get_categories_map(self, content_type: str) -> Dict[str, str]:
        categories = self.get_categories(content_type)
        category_map: Dict[str, str] = {}
        for category in categories:
            category_id = str(category.get("category_id", "")).strip()
            category_name = category.get("category_name", "").strip()
            if category_id:
                category_map[category_id] = category_name or "Outros"
        return category_map

    def get_categories(self, content_type: str) -> List[Dict[str, Any]]:
        if not self.is_connected:
            return []
        action = f"get_{content_type}_categories"
        result = self._make_api_request({"action": action})
        if isinstance(result, list):
            return result
        return []

    def get_vod_list(
        self,
        category_id: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if not self.is_connected:
            return []

        params: Dict[str, Any] = {"action": "get_vod_streams"}
        if category_id:
            params["category_id"] = category_id

        result = self._make_api_request(params)
        if not isinstance(result, list):
            return []

        category_map = self._get_categories_map("vod")
        for item in result:
            item_category_id = str(item.get("category_id", "")).strip()
            if "category_name" not in item or not item.get("category_name"):
                item["category_name"] = category_map.get(item_category_id, "Outros")

        if search:
            needle = search.lower().strip()
            result = [item for item in result if needle in item.get("name", "").lower()]

        result.sort(key=lambda item: item.get("name", "").lower())
        return result

    def get_series_list(
        self,
        category_id: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if not self.is_connected:
            return []

        params: Dict[str, Any] = {"action": "get_series"}
        if category_id:
            params["category_id"] = category_id

        result = self._make_api_request(params)
        if not isinstance(result, list):
            return []

        category_map = self._get_categories_map("series")
        for item in result:
            item_category_id = str(item.get("category_id", "")).strip()
            if "category_name" not in item or not item.get("category_name"):
                item["category_name"] = category_map.get(item_category_id, "Outros")

        if search:
            needle = search.lower().strip()
            result = [item for item in result if needle in item.get("name", "").lower()]

        result.sort(key=lambda item: item.get("name", "").lower())
        return result

    def get_series_details(self, series_id: str) -> Optional[Dict[str, Any]]:
        if not self.is_connected:
            return None

        result = self._make_api_request({"action": "get_series_info", "series_id": series_id})
        if not isinstance(result, dict):
            return None

        seasons: Dict[int, List[Dict[str, Any]]] = {}
        episodes_block = result.get("episodes", {})
        if isinstance(episodes_block, dict):
            for season_key, episodes in episodes_block.items():
                season_num = self._safe_int(season_key, -1)
                if season_num < 0 or not isinstance(episodes, list):
                    continue
                seasons[season_num] = sorted(
                    episodes,
                    key=lambda ep: self._safe_int(ep.get("episode_num", 0), 0),
                )

        result["seasons"] = seasons
        return result

    def _process_download_queue(self) -> None:
        while not self.stop_event.is_set():
            try:
                task_id = self.download_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if task_id is None:
                self.download_queue.task_done()
                break

            with self.task_lock:
                task = self.download_tasks.get(task_id)
                if not task:
                    self.download_queue.task_done()
                    continue
                if task.status == "cancelled":
                    self.download_queue.task_done()
                    continue

            self._execute_download(task)
            self.download_queue.task_done()

    def _execute_download(self, task: DownloadTask) -> None:
        filepath = Path(task.filepath)
        tmp_path = filepath.with_suffix(filepath.suffix + ".part")

        with self.task_lock:
            task.status = "downloading"
            task.start_time = datetime.now()
            task.error_message = None

        self.log.info("Download iniciado | task_id=%s | file=%s", task.task_id, filepath)

        try:
            filepath.parent.mkdir(parents=True, exist_ok=True)

            if filepath.exists():
                with self.task_lock:
                    task.status = "completed"
                    task.progress = 100.0
                    task.end_time = datetime.now()
                self.log.info(
                    "Download ignorado (arquivo já existe) | task_id=%s | file=%s",
                    task.task_id,
                    filepath,
                )
                return

            started_at = time.time()
            downloaded = 0

            with self.session.get(
                task.url,
                stream=True,
                timeout=(10, self.request_timeout),
                proxies=task.proxies,
            ) as response:
                response.raise_for_status()
                total_size = int(response.headers.get("content-length", 0))
                with self.task_lock:
                    task.total_size = total_size

                with open(tmp_path, "wb") as file_handle:
                    for chunk in response.iter_content(chunk_size=1024 * 256):
                        if not chunk:
                            continue

                        with self.task_lock:
                            if task.cancel_requested:
                                task.status = "cancelled"
                                task.end_time = datetime.now()
                                break

                        file_handle.write(chunk)
                        downloaded += len(chunk)
                        elapsed = max(time.time() - started_at, 0.001)
                        speed = downloaded / elapsed
                        progress = (downloaded / total_size * 100.0) if total_size > 0 else 0.0

                        with self.task_lock:
                            task.downloaded = downloaded
                            task.speed = speed
                            task.progress = progress

            with self.task_lock:
                final_status = task.status

            if final_status == "cancelled":
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
                self.log.info("Download cancelado | task_id=%s", task.task_id)
                return

            tmp_path.replace(filepath)
            with self.task_lock:
                task.status = "completed"
                task.progress = 100.0
                task.end_time = datetime.now()
            self.log.info("Download concluído | task_id=%s | file=%s", task.task_id, filepath)

        except Exception as error:  # noqa: BLE001
            with self.task_lock:
                task.status = "error"
                task.end_time = datetime.now()
                task.error_message = str(error)
            self.log.exception("Falha no download | task_id=%s", task.task_id)
            tmp_path.unlink(missing_ok=True)

    def queue_download(self, name: str, url: str, filepath: str, task_type: str) -> str:
        with self.state_lock:
            task_proxies = dict(self.proxies) if self.proxies else None

        task_id = str(uuid.uuid4())
        task = DownloadTask(
            task_id=task_id,
            name=name,
            filepath=filepath,
            url=url,
            task_type=task_type,
            proxies=task_proxies,
        )

        with self.task_lock:
            self.download_tasks[task_id] = task

        self.download_queue.put(task_id)
        self.log.info("Download enfileirado | task_id=%s | tipo=%s | name=%s", task_id, task_type, name)
        return task_id

    def download_movie(self, movie_info: Dict[str, Any]) -> str:
        with self.state_lock:
            if not self.server_url or not self.username or not self.password:
                raise RuntimeError("Não conectado a nenhum servidor.")
            server_url = self.server_url
            username = self.username
            password = self.password

        stream_id = movie_info.get("stream_id")
        if not stream_id:
            raise ValueError("Filme inválido: stream_id ausente.")

        movie_name = self._clean_filename(movie_info.get("name", "filme_desconhecido"))
        extension = movie_info.get("container_extension", "mp4")
        category_name = self._clean_filename(movie_info.get("category_name", "Outros"))

        file_name = f"{movie_name}.{extension}"
        file_path = self.base_dir / "filmes" / category_name / file_name
        download_url = f"{server_url}/movie/{username}/{password}/{stream_id}.{extension}"

        return self.queue_download(movie_name, download_url, str(file_path), "movie")

    def download_series_episode(
        self,
        series_info: Dict[str, Any],
        season_num: int,
        episode_info: Dict[str, Any],
    ) -> str:
        with self.state_lock:
            if not self.server_url or not self.username or not self.password:
                raise RuntimeError("Não conectado a nenhum servidor.")
            server_url = self.server_url
            username = self.username
            password = self.password

        episode_id = episode_info.get("id") or episode_info.get("episode_id")
        if not episode_id:
            raise ValueError("Episódio inválido: id ausente.")

        series_name = self._clean_filename(series_info.get("name", "serie_desconhecida"))
        ep_num = self._safe_int(episode_info.get("episode_num", 0), 0)
        ep_title = self._clean_filename(episode_info.get("title", f"Episodio {ep_num:02d}"))
        extension = episode_info.get("container_extension", "mp4")

        season_folder = f"Temporada {season_num:02d}"
        file_name = f"S{season_num:02d}E{ep_num:02d} - {ep_title}.{extension}"
        file_path = self.base_dir / "series" / series_name / season_folder / file_name
        download_url = f"{server_url}/series/{username}/{password}/{episode_id}.{extension}"

        task_label = f"{series_name} - S{season_num:02d}E{ep_num:02d}"
        return self.queue_download(task_label, download_url, str(file_path), "series")

    def download_full_season(
        self,
        series_info: Dict[str, Any],
        season_num: int,
        episodes: List[Dict[str, Any]],
    ) -> List[str]:
        task_ids: List[str] = []
        for episode in episodes:
            try:
                task_ids.append(self.download_series_episode(series_info, season_num, episode))
            except Exception:  # noqa: BLE001
                self.log.exception(
                    "Falha ao enfileirar episódio da temporada | series=%s | season=%s",
                    series_info.get("name", "desconhecida"),
                    season_num,
                )
        return task_ids

    def get_download_tasks(self) -> List[Dict[str, Any]]:
        with self.task_lock:
            snapshot = [task.to_dict() for task in self.download_tasks.values()]
        snapshot.sort(key=lambda task: task.get("created_at") or "", reverse=True)
        return snapshot

    def cancel_download(self, task_id: str) -> tuple[bool, str]:
        with self.task_lock:
            task = self.download_tasks.get(task_id)
            if not task:
                return False, "Tarefa não encontrada."
            if task.status in {"completed", "error", "cancelled"}:
                return False, f"Tarefa já está com status '{task.status}'."
            task.cancel_requested = True
            if task.status == "pending":
                task.status = "cancelled"
                task.end_time = datetime.now()
        self.log.info("Cancelamento solicitado | task_id=%s", task_id)
        return True, "Cancelamento solicitado."

    def shutdown(self) -> None:
        if self.stop_event.is_set():
            return
        self.stop_event.set()
        for _ in self.workers:
            self.download_queue.put(None)
        for worker in self.workers:
            worker.join(timeout=1)
        self.log.info("IPTVDownloader finalizado")
