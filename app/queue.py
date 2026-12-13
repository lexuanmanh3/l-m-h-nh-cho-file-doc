import json


class CloudQueue:
    def __init__(self, env):
        from google.cloud import tasks_v2
        self.client, self.env = tasks_v2.CloudTasksClient(), env

    def submit(self, task):
        from google.api_core.exceptions import AlreadyExists
        from google.cloud import tasks_v2
        from google.protobuf.duration_pb2 import Duration
        parent = self.client.queue_path(self.env.google_cloud_project, self.env.region, self.env.tasks_queue)
        try:
            self.client.create_task(request={"parent": parent, "task": {
                "name": parent + "/tasks/" + task["id"], "dispatch_deadline": Duration(seconds=1200),
                "http_request": {"http_method": tasks_v2.HttpMethod.POST,
                                 "url": self.env.worker_url.rstrip("/") + "/worker/task",
                                 "headers": {"Content-Type": "application/json"},
                                 "body": json.dumps({"job_id": task["job_id"], "task_id": task["id"]}).encode(),
                                 "oidc_token": {"service_account_email": self.env.tasks_service_account,
                                                "audience": self.env.worker_url.rstrip("/")}}}})
        except AlreadyExists:
            pass
