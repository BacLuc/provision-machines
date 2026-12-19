import io
import json

from pyinfra import host
from pyinfra.facts.files import File
from pyinfra.operations import files, server

from operations.filesystem import dirname_of
from operations.user import get_user_name

user = get_user_name()
junie = host.data.junie

if junie["enabled"]:
    junie_dir = f"/home/{user}/.junie"
    models_dir = f"{junie_dir}/models"
    with open(f"{dirname_of(__file__)}/files/aisix.json") as profile_file:
        profile = json.load(profile_file)
    profile["id"] = junie["model"]
    profile["apiKey"] = host.data.openwebui["openwebui_caller_key"]
    profile["primaryModel"]["id"] = junie["model"]
    profile["fasterModel"]["id"] = junie["model"]

    files.directory(
        name="Create Junie directory",
        path=junie_dir,
        user=user,
        group=user,
        mode="700",
    )

    files.directory(
        name="Create Junie models directory",
        path=models_dir,
        user=user,
        group=user,
        mode="700",
    )

    files.put(
        name="Deploy Aisix Junie model profile",
        src=io.StringIO(json.dumps(profile, indent=2) + "\n"),
        dest=f"{models_dir}/aisix.json",
        user=user,
        group=user,
        mode="600",
    )

    files.put(
        name="Deploy Junie default model config",
        src=f"{dirname_of(__file__)}/files/config.json",
        dest=f"{junie_dir}/config.json",
        user=user,
        group=user,
        mode="600",
    )

    files.directory(
        name="Create user environment directory",
        path=f"/home/{user}/.config/environment.d",
        user=user,
        group=user,
        mode="700",
    )

    files.put(
        name="Set Junie custom model environment",
        src=io.StringIO("JUNIE_MODEL=custom:aisix\n"),
        dest=f"/home/{user}/.config/environment.d/junie.conf",
        user=user,
        group=user,
        mode="600",
    )

    server.shell(
        name="Install Junie CLI",
        commands=["curl -fsSL https://junie.jetbrains.com/install.sh | bash"],
        _if=lambda: host.get_fact(File, f"/home/{user}/.local/bin/junie") is None,
    )
