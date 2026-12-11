import json
import urllib.error
import urllib.request

token_url = "https://public.ecr.aws/token/"
token = json.load(urllib.request.urlopen(token_url, timeout=8))["token"]
headers = {
    "Authorization": "Bearer " + token,
    "Accept": "application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json",
}
images = [
    ("docker/library/python", "3.12-slim"),
    ("docker/library/mysql", "8.4"),
    ("docker/library/node", "22-alpine"),
    ("docker/library/nginx", "1.27-alpine"),
]
for name, tag in images:
    url = f"https://public.ecr.aws/v2/{name}/manifests/{tag}"
    try:
        response = urllib.request.urlopen(
            urllib.request.Request(url, headers=headers), timeout=10
        )
        print(name + ":" + tag, response.status, response.headers.get("Docker-Content-Digest", ""))
    except urllib.error.HTTPError as error:
        print(name + ":" + tag, "HTTP", error.code, error.reason)
    except Exception as error:
        print(name + ":" + tag, type(error).__name__, str(error)[:180])
