import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

POSTGRES_IMAGE = "postgres:16.15-alpine"
BROKER_IMAGE = "eclipse-mosquitto:2.0.22"
# The same image Compose runs, pinned by digest.
MINIO_IMAGE = (
    "cgr.dev/chainguard/minio"
    "@sha256:e9cf6b99c226e9539ed0f14b6f00e37b07da153c7ba1f4f8709c807574b471ec"
)
BUCKET = "shelf"
ANONYMOUS_CONFIG = "listener 1883\nallow_anonymous true\npersistence false\n"


def wait_until(check: Callable[[], bool], timeout_s: float, every_s: float = 0.1) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(every_s)
    return check()


def _accepts_connections(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session")
def minio() -> Iterator[Any]:
    """A MinIO with the shelf bucket, as a minio client, an endpoint URL and the container."""
    from minio import Minio
    from testcontainers.community.minio import MinioContainer

    with MinioContainer(MINIO_IMAGE) as container:
        cfg = container.get_config()
        client = Minio(
            cfg["endpoint"],
            access_key=cfg["access_key"],
            secret_key=cfg["secret_key"],
            secure=False,
        )
        client.make_bucket(BUCKET)
        yield client, f"http://{cfg['endpoint']}", container


@pytest.fixture(scope="session")
def postgres_container() -> Iterator[Any]:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer(POSTGRES_IMAGE, driver=None) as container:
        yield container


@contextmanager
def running_broker(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, int, Any]]:
    from testcontainers.core.container import DockerContainer
    from testcontainers.core.wait_strategies import LogMessageWaitStrategy

    config = tmp_path_factory.mktemp("broker") / "mosquitto.conf"
    config.write_text(ANONYMOUS_CONFIG, encoding="utf-8")
    container = (
        DockerContainer(BROKER_IMAGE)
        .with_exposed_ports(1883)
        .with_volume_mapping(str(config), "/mosquitto/config/mosquitto.conf", "ro")
        .waiting_for(LogMessageWaitStrategy("mosquitto version .* running"))
    )
    with container:
        host, port = container.get_container_host_ip(), int(container.get_exposed_port(1883))
        if not wait_until(lambda: _accepts_connections(host, port), timeout_s=15.0):
            pytest.fail("the broker did not accept connections in 15 s")
        yield host, port, container


@pytest.fixture(scope="session")
def broker(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, int]]:
    with running_broker(tmp_path_factory) as (host, port, _):
        yield host, port


@pytest.fixture
def database(postgres_container: Any) -> Iterator[str]:
    """A migrated, empty database, as a connection string."""
    import psycopg

    from quietshelf.db.migrate import migrate

    url = postgres_container.get_connection_url()
    migrate(url)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("TRUNCATE readings, rejected RESTART IDENTITY")
    yield url


TAG = "v=1\nssid=Harbour Street\npass=tins-and-loaves\nsec=psk\ncooldown=0\ntick=60\n"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def upload_url(minio: Any) -> Iterator[str]:
    import uvicorn

    from quietshelf.upload.app import create_app
    from quietshelf.upload.signer import MinioSigner

    client, url, _ = minio
    port = free_port()
    app = create_app({"cam-harbour-1": "s3cret"}, MinioSigner(client, BUCKET, url))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    assert wait_until(lambda: server.started, timeout_s=10)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
