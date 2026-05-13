from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from config.settings import Source, load_sources
from database.db_manager import Database


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path)
    yield db
    db.conn.close()


@pytest.fixture
def books():
    return load_sources()["books"]


@pytest.fixture
def business():
    return Source("org", "https://example.org/", "beautifulsoup", "business", region="US")


@pytest.fixture
def product(books):
    return {
        "source": "books",
        "source_url": books.url,
        "scraped_at": "2026-05-01T12:00:00Z",
        "product_name": "A novel",
        "product_url": books.url + "novel",
        "price": 9.99,
    }


@pytest.fixture
def server():
    routes, requests = {}, []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            status, body = routes.get(self.path, (404, ""))
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}", routes, requests
        finally:
            http.shutdown()
            worker.join()
