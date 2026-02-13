/**
 * Script principal do IPTV Downloader
 * Funções utilitárias globais
 */

// Formatar bytes para unidades legíveis
function formatBytes(bytes) {
    if (bytes === 0 || !bytes) return '0 Bytes';
    
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

// Formatar velocidade de download
function formatSpeed(bytesPerSecond) {
    if (!bytesPerSecond || bytesPerSecond === 0) return '0 B/s';
    
    const k = 1024;
    const sizes = ['B/s', 'KB/s', 'MB/s', 'GB/s'];
    const i = Math.floor(Math.log(bytesPerSecond) / Math.log(k));
    
    return parseFloat((bytesPerSecond / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

// Formatar duração em segundos para horas/minutos
function formatDuration(seconds) {
    if (!seconds) return 'N/A';
    
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    
    if (hours > 0) {
        return `${hours}h ${minutes}m`;
    } else {
        return `${minutes}m`;
    }
}

// Mostrar notificação toast
function showToast(message, type = 'info') {
    const toastContainer = document.getElementById('toastContainer');
    
    if (!toastContainer) {
        // Criar container se não existir
        const container = document.createElement('div');
        container.id = 'toastContainer';
        container.style.position = 'fixed';
        container.style.top = '20px';
        container.style.right = '20px';
        container.style.zIndex = '9999';
        document.body.appendChild(container);
    }
    
    const toastId = 'toast-' + Date.now();
    const bgColor = type === 'success' ? 'bg-success' : 
                   type === 'error' ? 'bg-danger' : 
                   type === 'warning' ? 'bg-warning' : 'bg-info';
    
    const toastHTML = `
        <div id="${toastId}" class="toast show" role="alert">
            <div class="toast-header ${bgColor} text-white">
                <strong class="me-auto">
                    <i class="bi bi-${type === 'success' ? 'check-circle' : 
                                    type === 'error' ? 'x-circle' : 
                                    type === 'warning' ? 'exclamation-triangle' : 'info-circle'}"></i>
                    ${type === 'success' ? 'Sucesso' : 
                      type === 'error' ? 'Erro' : 
                      type === 'warning' ? 'Aviso' : 'Informação'}
                </strong>
                <button type="button" class="btn-close btn-close-white" data-bs-dismiss="toast"></button>
            </div>
            <div class="toast-body">
                ${message}
            </div>
        </div>
    `;
    
    document.getElementById('toastContainer').insertAdjacentHTML('beforeend', toastHTML);
    
    // Remover automaticamente após 5 segundos
    setTimeout(() => {
        const toast = document.getElementById(toastId);
        if (toast) {
            toast.classList.remove('show');
            setTimeout(() => toast.remove(), 300);
        }
    }, 5000);
}

// Verificar conexão com a internet
function checkInternetConnection() {
    return navigator.onLine;
}

// Mostrar spinner de carregamento
function showLoading(elementId) {
    const element = document.getElementById(elementId);
    if (element) {
        element.innerHTML = `
            <div class="text-center py-4">
                <div class="spinner-border text-primary" role="status">
                    <span class="visually-hidden">Carregando...</span>
                </div>
                <p class="mt-2">Carregando...</p>
            </div>
        `;
    }
}

// Atualizar contador de downloads ativos na navbar
function updateNavbarDownloadCount() {
    fetch('/api/get_downloads')
        .then(response => response.json())
        .then(data => {
            const activeDownloads = data.tasks.filter(t => 
                t.status === 'downloading' || t.status === 'pending'
            ).length;
            
            const downloadCount = document.getElementById('downloadCount');
            if (downloadCount) {
                if (activeDownloads > 0) {
                    downloadCount.textContent = activeDownloads;
                    downloadCount.classList.remove('d-none');
                } else {
                    downloadCount.classList.add('d-none');
                }
            }
        });
}

// Inicializar tooltips do Bootstrap
function initTooltips() {
    const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
    tooltipTriggerList.map(function (tooltipTriggerEl) {
        return new bootstrap.Tooltip(tooltipTriggerEl);
    });
}

// Inicializar popovers do Bootstrap
function initPopovers() {
    const popoverTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="popover"]'));
    popoverTriggerList.map(function (popoverTriggerEl) {
        return new bootstrap.Popover(popoverTriggerEl);
    });
}

// Debounce para otimizar chamadas de função
function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}

// Throttle para otimizar chamadas de função
function throttle(func, limit) {
    let inThrottle;
    return function() {
        const args = arguments;
        const context = this;
        if (!inThrottle) {
            func.apply(context, args);
            inThrottle = true;
            setTimeout(() => inThrottle = false, limit);
        }
    };
}

// Copiar texto para área de transferência
function copyToClipboard(text) {
    navigator.clipboard.writeText(text).then(() => {
        showToast('Copiado para área de transferência!', 'success');
    }).catch(err => {
        console.error('Erro ao copiar: ', err);
        showToast('Erro ao copiar texto', 'error');
    });
}

// Formatar data
function formatDate(dateString) {
    if (!dateString) return 'N/A';
    
    const date = new Date(dateString);
    return date.toLocaleDateString('pt-BR') + ' ' + date.toLocaleTimeString('pt-BR');
}

// Calcular tempo restante de download
function calculateTimeRemaining(downloaded, total, speed) {
    if (!speed || speed === 0) return 'Calculando...';
    
    const remainingBytes = total - downloaded;
    const secondsRemaining = remainingBytes / speed;
    
    if (secondsRemaining < 60) {
        return `${Math.ceil(secondsRemaining)} segundos`;
    } else if (secondsRemaining < 3600) {
        return `${Math.ceil(secondsRemaining / 60)} minutos`;
    } else {
        return `${Math.ceil(secondsRemaining / 3600)} horas`;
    }
}

// Inicializar quando o DOM estiver carregado
document.addEventListener('DOMContentLoaded', function() {
    // Inicializar tooltips e popovers
    initTooltips();
    initPopovers();
    
    // Atualizar contador de downloads a cada 10 segundos
    setInterval(updateNavbarDownloadCount, 10000);
    
    // Verificar conexão com a internet periodicamente
    setInterval(() => {
        if (!checkInternetConnection()) {
            showToast('Sem conexão com a internet', 'warning');
        }
    }, 30000);
    
    // Adicionar classe de animação a elementos com a classe 'fade-in'
    document.querySelectorAll('.fade-in').forEach((element, index) => {
        element.style.animationDelay = `${index * 0.1}s`;
    });
});