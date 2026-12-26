import os

bind = f"0.0.0.0:{os.environ['PORT']}"
workers = int(os.environ.get("WEB_CONCURRENCY", "4"))
worker_class = "gthread"
threads = 32
accesslog = None


def post_worker_init(worker):
    # every worker process loads the kill flags and polls Redis itself
    import provider
    provider.start_poller()