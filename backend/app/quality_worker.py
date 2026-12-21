from celery import Celery

from .config import PRODUCTION, redis_broker_url, validate_settings
from .db import SessionLocal
from .quality_engine import work

if PRODUCTION:
    validate_settings()
broker = redis_broker_url()
if broker is None:
    raise RuntimeError("Set REDIS_URL to a Redis broker URL before starting the Celery worker.")

celery_app = Celery("sentriq", broker=broker)
celery_app.conf.update(task_serializer="json", accept_content=["json"], task_ignore_result=True,
                       task_soft_time_limit=1400, task_time_limit=1450, worker_prefetch_multiplier=1,
                       broker_transport_options={"socket_connect_timeout": 5, "socket_timeout": 5})


@celery_app.task(name="sentriq.execute_contracts")
def run_contracts(run_id):
    work(run_id, SessionLocal)


@celery_app.task(name="sentriq.workflow")
def run_workflow(run_id):
    from .automation import run_graph
    run_graph(run_id)
