import requests
import os
import sys
import re
import json
import threading
import time
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Any
import queue

class DownloadTask:
    """Classe para representar uma tarefa de download"""
    def __init__(self, task_id: str, name: str, filepath: str, url: str, 
                 task_type: str = "movie", size: int = 0):
        self.task_id = task_id
        self.name = name
        self.filepath = filepath
        self.url = url
        self.task_type = task_type
        self.total_size = size
        self.downloaded = 0
        self.status = "pending"  # pending, downloading, completed, error
        self.progress = 0
        self.speed = 0
        self.start_time = None
        self.end_time = None
        self.error_message = None

class IPTVDownloader:
    """
    Uma classe para baixar conteúdo VOD (Filmes) e Séries de servidores IPTV
    que usam a API 'player_api.php', com suporte a proxy.
    """

    def __init__(self, base_dir="/media"):
        """
        Inicializa o downloader.

        Args:
            base_dir (str): O diretório base onde os arquivos serão salvos.
        """
        self.session = requests.Session()
        # User-Agent para simular um navegador comum.
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        })
        
        self.server_url = None
        self.username = None
        self.password = None
        self.current_server_name = None
        self.proxies = None
        
        self.servers_file = Path('servers.json')
        self.servers = self._load_servers()
        
        self.base_dir = Path(base_dir)
        # Regex para remover caracteres inválidos em nomes de arquivos/pastas.
        self.clean_filename_regex = re.compile(r'[<>:"/\\|?*]')
        
        # Gerenciamento de downloads ativos
        self.download_tasks: Dict[str, DownloadTask] = {}
        self.download_queue = queue.Queue()
        self.active_downloads = 0
        self.max_concurrent_downloads = 2
        
        # Inicia a thread de processamento da fila
        self.queue_thread = threading.Thread(target=self._process_download_queue, daemon=True)
        self.queue_thread.start()

    def _load_servers(self):
        """Carrega a configuração dos servidores de um arquivo JSON."""
        if self.servers_file.exists():
            try:
                with open(self.servers_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError) as e:
                print(f"Erro ao carregar o arquivo de servidores: {e}")
                return {}
        return {}

    def _save_servers(self):
        """Salva a configuração atual dos servidores em um arquivo JSON."""
        try:
            with open(self.servers_file, 'w', encoding='utf-8') as f:
                json.dump(self.servers, f, indent=4)
        except IOError as e:
            print(f"Erro ao salvar o arquivo de servidores: {e}")

    def _make_api_request(self, params, url=None, user=None, pwd=None, proxies=None):
        """
        Realiza uma requisição à API do servidor IPTV, com suporte a proxy.
        Pode usar credenciais e proxies temporários para teste.
        """
        api_url_base = url or self.server_url
        username = user or self.username
        password = pwd or self.password
        request_proxies = proxies or self.proxies

        if not api_url_base or not username or not password:
            return None
            
        full_params = { 'username': username, 'password': password, **params }
        api_url = f"{api_url_base}/player_api.php"
        
        try:
            response = self.session.get(api_url, params=full_params, timeout=30, proxies=request_proxies)
            response.raise_for_status()
            
            return response.json() if response.text else {}
        except requests.exceptions.ProxyError as e:
            print(f"Erro de Conexão com o Proxy: {e}")
        except requests.exceptions.RequestException as e:
            print(f"Erro de rede ao contatar a API: {e}")
        except json.JSONDecodeError:
            print(f"Erro: A resposta do servidor não é um JSON válido.")
        return None

    def _clean_filename(self, filename):
        """Remove caracteres inválidos para nomes de arquivos e substitui por espaço."""
        return self.clean_filename_regex.sub(' ', filename).strip()

    def _test_and_set_connection(self, name, url, user, pwd, proxy_str=None):
        """
        Testa uma conexão com suporte a proxy e, se bem-sucedida, define-a como ativa.
        """
        print(f"Testando conexão com o servidor '{name}'...")
        
        proxies = None
        if proxy_str:
            if not proxy_str.startswith(('http://', 'https://')):
                proxy_str = 'http://' + proxy_str
            proxies = { "http": proxy_str, "https": proxy_str }

        try:
            response = self._make_api_request({}, url=url, user=user, pwd=pwd, proxies=proxies)
            
            if response and response.get('user_info', {}).get('auth', 0) == 1:
                self.server_url = url
                self.username = user
                self.password = pwd
                self.current_server_name = name
                self.proxies = proxies
                return True
            else:
                return False
                
        except Exception as e:
            print(f"Erro na conexão: {e}")
            return False

    def connect_to_server(self, server_name=None, url=None, username=None, password=None, proxy=None):
        """
        Conecta a um servidor IPTV.
        
        Args:
            server_name: Nome do servidor (para servidores salvos)
            url: URL do servidor (para nova conexão)
            username: Nome de usuário
            password: Senha
            proxy: Proxy opcional
            
        Returns:
            tuple: (success, message)
        """
        if server_name and server_name in self.servers:
            # Conectar a servidor salvo
            server_data = self.servers[server_name]
            if self._test_and_set_connection(server_name, server_data['url'], 
                                           server_data['username'], 
                                           server_data['password'], 
                                           server_data.get('proxy')):
                return True, f"Conectado ao servidor '{server_name}'"
            else:
                return False, "Falha na conexão"
        elif url and username and password:
            # Nova conexão
            if not server_name:
                server_name = url.split('//')[1].split(':')[0]
            
            if self._test_and_set_connection(server_name, url, username, password, proxy):
                # Salvar servidor
                self.servers[server_name] = {
                    'url': url,
                    'username': username,
                    'password': password,
                    'proxy': proxy or ''
                }
                self._save_servers()
                return True, f"Conexão bem-sucedida! Servidor '{server_name}' salvo."
            else:
                return False, "Falha na conexão. Verifique os dados."
        else:
            return False, "Dados insuficientes para conexão"

    def get_saved_servers(self):
        """Retorna a lista de servidores salvos."""
        return list(self.servers.keys())

    def get_categories(self, content_type):
        """Obtém categorias para VOD ou Séries."""
        if not self.current_server_name:
            return []
            
        action = f"get_{content_type}_categories"
        result = self._make_api_request({'action': action})
        return result if result else []

    def get_vod_list(self, category_id=None, search=None):
        """Obtém a lista de filmes VOD."""
        if not self.current_server_name:
            return []
            
        params = {'action': 'get_vod_streams'}
        if category_id:
            params['category_id'] = category_id
            
        result = self._make_api_request(params)
        if not result:
            return []
            
        if search:
            search = search.lower()
            result = [item for item in result if search in item.get('name', '').lower()]
            
        return result

    def get_series_list(self, category_id=None, search=None):
        """Obtém a lista de séries."""
        if not self.current_server_name:
            return []
            
        params = {'action': 'get_series'}
        if category_id:
            params['category_id'] = category_id
            
        result = self._make_api_request(params)
        if not result:
            return []
            
        if search:
            search = search.lower()
            result = [item for item in result if search in item.get('name', '').lower()]
            
        return result

    def get_series_details(self, series_id):
        """Obtém detalhes de uma série específica."""
        if not self.current_server_name:
            return None
            
        result = self._make_api_request({'action': 'get_series_info', 'series_id': series_id})
        return result

    def _process_download_queue(self):
        """Processa a fila de downloads em segundo plano."""
        while True:
            task_id = self.download_queue.get()
            if task_id is None:  # Sinal para parar
                break
                
            if task_id in self.download_tasks:
                task = self.download_tasks[task_id]
                self._execute_download(task)
            
            self.download_queue.task_done()

    def _execute_download(self, task: DownloadTask):
        """Executa o download de uma tarefa."""
        task.status = "downloading"
        task.start_time = datetime.now()
        
        try:
            filepath = Path(task.filepath)
            filepath.parent.mkdir(parents=True, exist_ok=True)
            
            if filepath.exists():
                task.status = "completed"
                task.progress = 100
                task.end_time = datetime.now()
                return True
            
            with self.session.get(task.url, stream=True, timeout=30, 
                                 proxies=self.proxies) as response:
                response.raise_for_status()
                
                total_size = int(response.headers.get('content-length', 0))
                task.total_size = total_size
                
                downloaded = 0
                start_time = time.time()
                
                with open(filepath, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)
                            
                            # Atualizar progresso
                            if total_size > 0:
                                task.progress = (downloaded / total_size) * 100
                            
                            # Calcular velocidade
                            elapsed = time.time() - start_time
                            if elapsed > 0:
                                task.speed = downloaded / elapsed
                            
                            task.downloaded = downloaded
                            
            task.status = "completed"
            task.progress = 100
            task.end_time = datetime.now()
            return True
            
        except Exception as e:
            task.status = "error"
            task.error_message = str(e)
            task.end_time = datetime.now()
            return False

    def queue_download(self, name: str, url: str, filepath: str, task_type: str = "movie") -> str:
        """
        Adiciona um download à fila.
        
        Returns:
            str: ID da tarefa
        """
        import uuid
        task_id = str(uuid.uuid4())
        
        task = DownloadTask(
            task_id=task_id,
            name=name,
            url=url,
            filepath=filepath,
            task_type=task_type
        )
        
        self.download_tasks[task_id] = task
        self.download_queue.put(task_id)
        
        return task_id

    def download_movie(self, movie_info: Dict) -> str:
        """Prepara e agenda o download de um filme."""
        if not self.current_server_name:
            raise Exception("Não conectado a um servidor")
        
        movie_name = self._clean_filename(movie_info.get('name', 'filme_desconhecido'))
        extension = movie_info.get('container_extension', 'mp4')
        category_name = self._clean_filename(movie_info.get('category_name', 'Outros'))
        
        file_name = f"{movie_name}.{extension}"
        file_path = str(self.base_dir / "filmes" / category_name / file_name)
        
        download_url = f"{self.server_url}/movie/{self.username}/{self.password}/{movie_info['stream_id']}.{extension}"
        
        return self.queue_download(movie_name, download_url, file_path, "movie")

    def download_series_episode(self, series_info: Dict, season_num: int, episode_info: Dict) -> str:
        """Prepara e agenda o download de um episódio de série."""
        if not self.current_server_name:
            raise Exception("Não conectado a um servidor")
        
        series_name = self._clean_filename(series_info.get('name', 'serie_desconhecida'))
        ep_num = int(episode_info.get('episode_num', 0))
        ep_title = self._clean_filename(episode_info.get('title', f'Episodio {ep_num:02d}'))
        extension = episode_info.get('container_extension', 'mp4')
        
        season_folder = f"Temporada {season_num:02d}"
        file_name = f"S{season_num:02d}E{ep_num:02d} - {ep_title}.{extension}"
        file_path = str(self.base_dir / "series" / series_name / season_folder / file_name)
        
        download_url = f"{self.server_url}/series/{self.username}/{self.password}/{episode_info['id']}.{extension}"
        
        return self.queue_download(
            f"{series_name} - S{season_num:02d}E{ep_num:02d}",
            download_url,
            file_path,
            "series"
        )

    def get_download_tasks(self):
        """Retorna todas as tarefas de download."""
        return self.download_tasks

    def get_download_task(self, task_id: str):
        """Retorna uma tarefa de download específica."""
        return self.download_tasks.get(task_id)

    def cancel_download(self, task_id: str):
        """Cancela uma tarefa de download."""
        if task_id in self.download_tasks:
            task = self.download_tasks[task_id]
            if task.status == "pending":
                task.status = "cancelled"
                return True
        return False

    def delete_server(self, server_name: str):
        """Remove um servidor da lista."""
        if server_name in self.servers:
            del self.servers[server_name]
            self._save_servers()
            
            if self.current_server_name == server_name:
                self.current_server_name = None
                self.server_url = None
                self.username = None
                self.password = None
                self.proxies = None
            
            return True
        return False

# Instância global do downloader
downloader = IPTVDownloader(base_dir="downloads")