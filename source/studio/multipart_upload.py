"""Stream browser multipart bodies to disk with bounded parser memory."""
import email.parser
import email.policy
from pathlib import Path

from .storage import StudioError

CHUNK = 1024 * 1024
FIELDS = {'file', 'original_file', 'crop', 'replace_asset_id', 'project_id', 'purpose',
          'revision', 'scene_index', 'upload_id', 'description', 'video_edit',
          'input_id', 'original_input_id', 'frame_fit', 'reference_scene_id'}


class Reader:
    def __init__(self, stream, length):
        self.stream, self.left, self.buffer = stream, length, b''

    def fill(self):
        if not self.left:
            raise StudioError('Загрузка оборвалась до конца файла.', 400)
        block = self.stream.read(min(CHUNK, self.left))
        if not block:
            raise StudioError('Загрузка оборвалась до конца файла.', 400)
        self.left -= len(block)
        self.buffer += block

    def until(self, marker, sink, limit=None, boundary=False):
        written = 0
        while True:
            at = self.buffer.find(marker)
            if boundary:
                while at >= 0:
                    while len(self.buffer) < at + len(marker) + 2:
                        self.fill()
                    if self.buffer[at+len(marker):at+len(marker)+2] in (b'--', b'\r\n'):
                        break
                    at = self.buffer.find(marker, at+1)
            if at >= 0:
                block, self.buffer = self.buffer[:at], self.buffer[at+len(marker):]
            else:
                count = max(0, len(self.buffer)-len(marker)-2)
                block, self.buffer = self.buffer[:count], self.buffer[count:]
            written += len(block)
            if limit is not None and written > limit:
                raise StudioError('Слишком длинные служебные поля загрузки.', 400)
            sink.write(block)
            if at >= 0:
                return
            self.fill()


def parse(stream, length, content_type, folder):
    import io
    header = email.parser.BytesParser(policy=email.policy.default).parsebytes(
        ('Content-Type: '+content_type+'\r\n\r\n').encode('ascii'))
    boundary = header.get_boundary()
    if not boundary or len(boundary) > 200 or '\r' in boundary or '\n' in boundary:
        raise StudioError('Некорректная граница multipart-загрузки.')
    marker = b'--'+boundary.encode('ascii')
    reader = Reader(stream, length)
    first = io.BytesIO()
    reader.until(b'\r\n', first, 2048)
    if first.getvalue() != marker:
        raise StudioError('Некорректная multipart-загрузка.')
    parts = {}
    while True:
        raw = io.BytesIO()
        reader.until(b'\r\n\r\n', raw, 64*1024)
        part = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw.getvalue()+b'\r\n\r\n')
        name = part.get_param('name', header='content-disposition')
        if name not in FIELDS or name in parts or part.defects or part.is_multipart() or part.get_content_disposition() != 'form-data':
            raise StudioError('Некорректные поля загрузки.')
        filename = part.get_filename()
        if name in ('file', 'original_file'):
            filename = filename or 'reference'
            path = Path(folder)/(str(len(parts))+Path(filename).suffix.lower())
            with path.open('xb') as sink:
                reader.until(b'\r\n'+marker, sink, boundary=True)
            parts[name] = (filename, path)
        else:
            sink = io.BytesIO()
            reader.until(b'\r\n'+marker, sink, 64*1024, boundary=True)
            parts[name] = (None, sink.getvalue())
        while len(reader.buffer) < 2:
            reader.fill()
        tail, reader.buffer = reader.buffer[:2], reader.buffer[2:]
        if tail == b'--':
            # Consume the optional final CRLF, rejecting unparsed extra payload.
            if reader.left > 2 or len(reader.buffer) > 2:
                raise StudioError('Лишние данные после загрузки.')
            while reader.left:
                reader.fill()
            if reader.buffer not in (b'', b'\r\n'):
                raise StudioError('Некорректное окончание загрузки.')
            return parts
        if tail != b'\r\n':
            raise StudioError('Некорректная multipart-загрузка.')
