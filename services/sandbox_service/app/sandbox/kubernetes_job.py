import logging
import time
from datetime import datetime, timezone
from uuid import uuid4

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from urllib3.exceptions import HTTPError

from app.core.config import settings
from app.sandbox.container import ContainerResult


logger = logging.getLogger(__name__)


def build_job_manifest(
    name: str,
    code: str,
    timeout: int,
) -> dict:
    """Build a restricted Kubernetes Job for Python execution."""

    if not 1 <= timeout <= settings.max_execution_timeout:
        raise ValueError("Invalid execution timeout.")

    if not code or len(code) > settings.max_code_size:
        raise ValueError("Invalid code size.")

    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": name,
            "namespace": "sandbox",
            "labels": {
                "app": "sourcely-sandbox-execution",
            },
        },
        "spec": {
            "completions": 1,
            "parallelism": 1,
            "backoffLimit": 0,
            "activeDeadlineSeconds": 40 + timeout,
            "ttlSecondsAfterFinished": 300,
            "template": {
                "metadata": {
                    "labels": {
                        "app": "sourcely-sandbox-execution",
                    },
                },
                "spec": {
                    "restartPolicy": "Never",
                    "automountServiceAccountToken": False,
                    "enableServiceLinks": False,
                    "terminationGracePeriodSeconds": 1,
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 65534,
                        "runAsGroup": 65534,
                        "fsGroup": 65534,
                        "seccompProfile": {
                            "type": "RuntimeDefault",
                        },
                    },
                    "containers": [
                        {
                            "name": "python-executor",
                            "image": "python:3.12-slim",
                            "imagePullPolicy": "IfNotPresent",
                            "command": [
                                "python", "-I", "-B", "-u", "-c",
                            ],
                            "args": [code.replace("$", "$$")],
                            "workingDir": "/tmp",
                            "securityContext": {
                                "privileged": False,
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "capabilities": {
                                    "drop": ["ALL"],
                                },
                            },
                            "resources": {
                                "requests": {
                                    "cpu": "100m",
                                    "memory": "64Mi",
                                },
                                "limits": {
                                    "cpu": "500m",
                                    "memory": "128Mi",
                                },
                            },
                            "volumeMounts": [
                                {
                                    "name": "tmp",
                                    "mountPath": "/tmp",
                                },
                            ],
                        },
                    ],
                    "volumes": [
                        {
                            "name": "tmp",
                            "emptyDir": {
                                "medium": "Memory",
                                "sizeLimit": "16Mi",
                            },
                        },
                    ],
                },
            },
        },
    }

class KubernetesJobManager:
    """Execute Python code using restricted Kubernetes Jobs."""

    NAMESPACE = "sandbox"
    POLL_INTERVAL = 0.5
    API_TIMEOUT = (3, 5)

    def execute(self, code: str, timeout: int) -> ContainerResult:
        name = f"sandbox-{uuid4().hex}"
        manifest = build_job_manifest(name, code, timeout)

        start_time = time.monotonic()
        api_client = None
        batch_api = None
        creation_attempted = False
        pod = None

        stdout = ""
        stderr = ""
        status = "failed"
        exit_code = None

        try:
            configuration = client.Configuration()

            config.load_incluster_config(
                client_configuration=configuration,
            )

            api_client = client.ApiClient(configuration)
            batch_api = client.BatchV1Api(api_client)
            core_api = client.CoreV1Api(api_client)

            creation_attempted = True

            batch_api.create_namespaced_job(
                namespace=self.NAMESPACE,
                body=manifest,
                _request_timeout=self.API_TIMEOUT,
            )

            # Includes startup and API coordination time.
            deadline = time.monotonic() + timeout + 50

            while time.monotonic() < deadline:
                job = batch_api.read_namespaced_job(
                    name=name,
                    namespace=self.NAMESPACE,
                    _request_timeout=self.API_TIMEOUT,
                )

                pods = core_api.list_namespaced_pod(
                    namespace=self.NAMESPACE,
                    label_selector=f"batch.kubernetes.io/job-name={name}",
                    _request_timeout=self.API_TIMEOUT,
                )

                if pods.items:
                    pod = pods.items[0]

                    for container_status in (
                        pod.status.container_statuses or []
                    ):
                        if container_status.name != "python-executor":
                            continue

                        state = container_status.state

                        if state.terminated:
                            terminated = state.terminated
                            exit_code = terminated.exit_code

                            status = (
                                "success"
                                if exit_code == 0
                                else "failed"
                            )

                            if (
                                terminated.started_at
                                and terminated.finished_at
                            ):
                                elapsed = (
                                    terminated.finished_at
                                    - terminated.started_at
                                ).total_seconds()

                                if elapsed > timeout:
                                    status = "timeout"

                            break

                        if state.running and state.running.started_at:
                            elapsed = (
                                datetime.now(timezone.utc)
                                - state.running.started_at
                            ).total_seconds()

                            if elapsed >= timeout:
                                status = "timeout"

                        break

                failed_condition = next(
                    (
                        condition
                        for condition in job.status.conditions or []
                        if condition.type == "Failed"
                        and condition.status == "True"
                    ),
                    None,
                )

                if failed_condition is not None:
                    if failed_condition.reason == "DeadlineExceeded":
                        status = "timeout"
                    elif exit_code is None:
                        stderr = "Kubernetes Job failed."

                    break

                if exit_code is not None or status == "timeout":
                    break

                time.sleep(self.POLL_INTERVAL)

            else:
                status = "timeout"
                stderr = "Kubernetes execution deadline exceeded."

            if pod is not None:
                try:
                    stdout = core_api.read_namespaced_pod_log(
                        name=pod.metadata.name,
                        namespace=self.NAMESPACE,
                        container="python-executor",
                        limit_bytes=settings.output_limit,
                        _request_timeout=self.API_TIMEOUT,
                    )

                except (ApiException, HTTPError):
                    logger.warning(
                        "Unable to retrieve logs for Job %s",
                        name,
                    )

                    stderr = (
                        stderr or "Execution logs unavailable."
                    )

                    if status == "success":
                        status = "failed"

        except (ApiException, ConfigException, HTTPError, OSError):
            logger.exception(
                "Kubernetes execution failed for Job %s",
                name,
            )

            status = "failed"
            stderr = "Kubernetes execution infrastructure error."

        finally:
            if creation_attempted and batch_api is not None:
                try:
                    batch_api.delete_namespaced_job(
                        name=name,
                        namespace=self.NAMESPACE,
                        propagation_policy="Foreground",
                        _request_timeout=self.API_TIMEOUT,
                    )

                except ApiException as exc:
                    if exc.status != 404:
                        logger.warning(
                            "Unable to clean up Job %s",
                            name,
                        )

                except (HTTPError, OSError):
                    logger.warning(
                        "Unable to clean up Job %s",
                        name,
                    )

            if api_client is not None:
                api_client.close()

        return ContainerResult(
            status=status,
            stdout=stdout[:settings.output_limit],
            stderr=stderr[:settings.output_limit],
            exit_code=exit_code,
            duration_ms=(time.monotonic() - start_time) * 1000,
            container_id=pod.metadata.name if pod else None,
        )

    def close(self) -> None:
        """No persistent Kubernetes client requires cleanup."""