import json
from pathlib import Path
from huggingface_hub import hf_hub_download

REPO_ID = "GloriaGeng/REALM-Bench"
REMOTE_FILENAME = "JSSP/J2.json"
LOCAL_COPY = Path("data/J2.json")


def _read_j2(path: Path) -> dict:
    """Check the J2 structure before using or caching a download."""
    with path.open(encoding="utf-8") as source:
        data = json.load(source)
    if not isinstance(data, dict) or data.get("tier") != "J2":
        raise ValueError("Jeu de données J2 attendu.")
    instances = data.get("instances")
    if not isinstance(instances, list) or not instances or len(instances) != data.get("num_instances"):
        raise ValueError("Nombre d’instances J2 incohérent.")
    seen: set[str] = set()
    for item in instances:
        name = item.get("instance_id") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError("Identifiant d’instance manquant ou dupliqué.")
        seen.add(name)
        jobs = item.get("jobs")
        if not isinstance(jobs, list) or not jobs or len(jobs) != item.get("num_jobs"):
            raise ValueError(f"{name} : liste de jobs invalide.")
        machines: set[int] = set()
        for job in jobs:
            if not isinstance(job, list) or not job:
                raise ValueError(f"{name} : gamme vide ou invalide.")
            for index, op in enumerate(job, 1):
                if (not isinstance(op, dict) or op.get("operation") != index
                        or type(op.get("machine")) is not int or op["machine"] < 1
                        or type(op.get("processing_time")) is not int or op["processing_time"] < 1):
                    raise ValueError(f"{name} : opération invalide.")
                machines.add(op["machine"])
        if len(machines) != item.get("num_machines"):
            raise ValueError(f"{name} : nombre de machines incohérent.")
        events = item.get("disruptions", [])
        if not isinstance(events, list) or any(not isinstance(e, dict) for e in events):
            raise ValueError(f"{name} : événements invalides.")
        for event in events:
            if event.get("type") in ("supply_delay", "machine_breakdown"):
                if (type(event.get("start_time")) is not int or event["start_time"] < 0
                        or type(event.get("duration")) is not int or event["duration"] <= 0):
                    raise ValueError(f"{name} : intervalle invalide.")
                if event["type"] == "machine_breakdown" and event.get("machine_id") not in machines:
                    raise ValueError(f"{name} : machine inconnue.")
    return data


def load_j2_dataset(force_download: bool = False) -> dict:
    LOCAL_COPY.parent.mkdir(parents=True, exist_ok=True)

    if LOCAL_COPY.exists() and not force_download:
        return _read_j2(LOCAL_COPY)

    downloaded_path = hf_hub_download(
        repo_id=REPO_ID,
        filename=REMOTE_FILENAME,
        repo_type="dataset",
    )
    data = _read_j2(Path(downloaded_path))

    with LOCAL_COPY.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    return data


if __name__ == "__main__":
    dataset = load_j2_dataset()
    instances = dataset.get("instances", [])
    print(f"Loaded {len(instances)} instances from J2.json")
    if instances:
        first = instances[0]
        print("First instance keys:", list(first.keys()))
        print("Jobs count:", len(first.get("jobs", [])))
        print("Disruptions count:", len(first.get("disruptions", [])))
