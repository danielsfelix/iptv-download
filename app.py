from flask import Flask, render_template, request, jsonify, send_from_directory
from flask_socketio import SocketIO, emit
from iptv_downloader import downloader
import json
import os
from datetime import datetime
import threading

app = Flask(__name__)
app.config['SECRET_KEY'] = 'iptv-downloader-secret-key'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Thread para atualizar status dos downloads
status_thread = None
stop_thread = False

def emit_download_status():
    """Emite o status dos downloads periodicamente via SocketIO."""
    global stop_thread
    import time
    
    while not stop_thread:
        try:
            tasks = downloader.get_download_tasks()
            tasks_list = []
            
            for task_id, task in tasks.items():
                tasks_list.append({
                    'id': task.task_id,
                    'name': task.name,
                    'type': task.task_type,
                    'status': task.status,
                    'progress': task.progress,
                    'speed': task.speed,
                    'downloaded': task.downloaded,
                    'total_size': task.total_size,
                    'start_time': task.start_time.isoformat() if task.start_time else None,
                    'end_time': task.end_time.isoformat() if task.end_time else None,
                    'error_message': task.error_message
                })
            
            socketio.emit('download_status', {'tasks': tasks_list})
        except Exception as e:
            print(f"Erro ao emitir status: {e}")
        
        time.sleep(1)  # Atualizar a cada segundo

@app.route('/')
def index():
    """Página principal."""
    return render_template('index.html',
                         connected=downloader.current_server_name is not None,
                         server_name=downloader.current_server_name)

@app.route('/login')
def login():
    """Página de login/configuração."""
    servers = downloader.get_saved_servers()
    return render_template('login.html', servers=servers)

@app.route('/movies')
def movies():
    """Página de filmes."""
    if not downloader.current_server_name:
        return render_template('error.html', 
                             message="Você não está conectado a um servidor")
    
    categories = downloader.get_categories('vod')
    return render_template('movies.html', 
                         categories=categories,
                         server_name=downloader.current_server_name)

@app.route('/series')
def series():
    """Página de séries."""
    if not downloader.current_server_name:
        return render_template('error.html', 
                             message="Você não está conectado a um servidor")
    
    categories = downloader.get_categories('series')
    return render_template('series.html', 
                         categories=categories,
                         server_name=downloader.current_server_name)

@app.route('/downloads')
def downloads():
    """Página de downloads."""
    return render_template('downloads.html')

@app.route('/api/connect', methods=['POST'])
def api_connect():
    """API para conectar a um servidor."""
    data = request.json
    
    if 'server_name' in data:
        # Conectar a servidor salvo
        success, message = downloader.connect_to_server(
            server_name=data['server_name']
        )
    else:
        # Nova conexão
        success, message = downloader.connect_to_server(
            url=data['url'],
            username=data['username'],
            password=data['password'],
            proxy=data.get('proxy', '')
        )
    
    return jsonify({
        'success': success,
        'message': message,
        'server_name': downloader.current_server_name
    })

@app.route('/api/disconnect', methods=['POST'])
def api_disconnect():
    """API para desconectar do servidor atual."""
    downloader.current_server_name = None
    downloader.server_url = None
    downloader.username = None
    downloader.password = None
    downloader.proxies = None
    
    return jsonify({'success': True, 'message': 'Desconectado'})

@app.route('/api/delete_server', methods=['POST'])
def api_delete_server():
    """API para deletar um servidor salvo."""
    data = request.json
    success = downloader.delete_server(data['server_name'])
    
    return jsonify({
        'success': success,
        'message': 'Servidor deletado' if success else 'Servidor não encontrado'
    })

@app.route('/api/get_movies', methods=['GET'])
def api_get_movies():
    """API para obter lista de filmes."""
    category_id = request.args.get('category_id')
    search = request.args.get('search')
    
    movies = downloader.get_vod_list(category_id, search)
    return jsonify({'movies': movies})

@app.route('/api/get_series', methods=['GET'])
def api_get_series():
    """API para obter lista de séries."""
    category_id = request.args.get('category_id')
    search = request.args.get('search')
    
    series = downloader.get_series_list(category_id, search)
    return jsonify({'series': series})

@app.route('/api/get_series_details', methods=['GET'])
def api_get_series_details():
    """API para obter detalhes de uma série."""
    series_id = request.args.get('series_id')
    
    details = downloader.get_series_details(series_id)
    if details and 'episodes' in details:
        # Organizar episódios por temporada
        seasons = {}
        for season_str, episodes in details['episodes'].items():
            try:
                season_num = int(season_str)
                seasons[season_num] = episodes
            except:
                continue
        
        details['seasons'] = seasons
    
    return jsonify({'details': details})

@app.route('/api/download_movie', methods=['POST'])
def api_download_movie():
    """API para iniciar download de um filme."""
    data = request.json
    
    try:
        task_id = downloader.download_movie(data['movie'])
        return jsonify({
            'success': True,
            'task_id': task_id,
            'message': 'Download adicionado à fila'
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 400

@app.route('/api/download_episode', methods=['POST'])
def api_download_episode():
    """API para iniciar download de um episódio."""
    data = request.json
    
    try:
        task_id = downloader.download_series_episode(
            data['series'],
            data['season'],
            data['episode']
        )
        return jsonify({
            'success': True,
            'task_id': task_id,
            'message': 'Download adicionado à fila'
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 400

@app.route('/api/get_downloads', methods=['GET'])
def api_get_downloads():
    """API para obter status dos downloads."""
    tasks = downloader.get_download_tasks()
    tasks_list = []
    
    for task_id, task in tasks.items():
        tasks_list.append({
            'id': task.task_id,
            'name': task.name,
            'type': task.task_type,
            'status': task.status,
            'progress': task.progress,
            'speed': task.speed,
            'downloaded': task.downloaded,
            'total_size': task.total_size,
            'start_time': task.start_time.isoformat() if task.start_time else None,
            'end_time': task.end_time.isoformat() if task.end_time else None,
            'error_message': task.error_message
        })
    
    return jsonify({'tasks': tasks_list})

@app.route('/api/cancel_download', methods=['POST'])
def api_cancel_download():
    """API para cancelar um download."""
    data = request.json
    success = downloader.cancel_download(data['task_id'])
    
    return jsonify({
        'success': success,
        'message': 'Download cancelado' if success else 'Não foi possível cancelar'
    })

@app.route('/api/get_connection_status', methods=['GET'])
def api_get_connection_status():
    """API para verificar status da conexão."""
    return jsonify({
        'connected': downloader.current_server_name is not None,
        'server_name': downloader.current_server_name
    })

@app.route('/browse')
def browse():
    """Navegador de arquivos baixados."""
    path = request.args.get('path', '')
    base_path = Path(downloader.base_dir)
    
    if path:
        full_path = base_path / path
    else:
        full_path = base_path
    
    try:
        items = []
        for item in full_path.iterdir():
            items.append({
                'name': item.name,
                'path': str(item.relative_to(base_path)),
                'is_dir': item.is_dir(),
                'size': item.stat().st_size if item.is_file() else 0
            })
        
        items.sort(key=lambda x: (not x['is_dir'], x['name']))
        
        return jsonify({
            'success': True,
            'path': path,
            'items': items,
            'parent': str(full_path.parent.relative_to(base_path)) if full_path != base_path else None
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@socketio.on('connect')
def handle_connect():
    """Handles client connection to SocketIO."""
    print('Client connected')
    global status_thread, stop_thread
    
    if status_thread is None:
        stop_thread = False
        status_thread = threading.Thread(target=emit_download_status)
        status_thread.start()

@socketio.on('disconnect')
def handle_disconnect():
    """Handles client disconnection from SocketIO."""
    print('Client disconnected')
    # Não paramos a thread aqui para que continue servindo outros clientes

if __name__ == '__main__':
    # Criar diretório de downloads se não existir
    os.makedirs("downloads", exist_ok=True)
    os.makedirs("downloads/filmes", exist_ok=True)
    os.makedirs("downloads/series", exist_ok=True)
    
    print("=" * 50)
    print("IPTV Web Downloader")
    print("=" * 50)
    print(f"Acesse: http://localhost:5000")
    print("=" * 50)
    
    socketio.run(app, debug=True, host='0.0.0.0', port=5000, allow_unsafe_werkzeug=True)