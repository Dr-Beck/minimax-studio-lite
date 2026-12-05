"""Modern, Studio-owned file pickers; only the user's selection grants a path."""
from .native_picker import _choose


def choose_video():
    paths = _choose('Открыть исходник без копирования', folder=False,
                    filters=[{'name': 'Видео', 'pattern': '*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v'}])
    return paths[0] if paths else None


def choose_audio():
    paths = _choose('Выбрать музыку без копирования', folder=False,
                    filters=[{'name': 'Аудио', 'pattern': '*.wav;*.mp3;*.flac;*.m4a;*.ogg;*.aac;*.opus'},
                             {'name': 'Все файлы', 'pattern': '*.*'}])
    return paths[0] if paths else None


def choose_references(initial_dir):
    return _choose('Выбрать референсы', initial_dir, folder=False, multiple=True,
                   filters=[{'name': 'Фото, видео и аудио',
                             'pattern': '*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v;*.wav;*.mp3;*.flac;*.m4a;*.ogg'},
                            {'name': 'Все файлы', 'pattern': '*.*'}]) or None
