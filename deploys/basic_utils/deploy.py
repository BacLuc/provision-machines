import io

from pyinfra import host, local
from pyinfra.facts.files import Directory, File
from pyinfra.operations import (
    apt,
    files,
    flatpak,
    server,
    snap,
)

from operations.filesystem import DEPLOYS_DIR, dirname_of
from operations.homebrew import HOMEBREW_BIN, user_brew_bin
from operations.user import get_user_name

user = get_user_name()

basic_utils = host.data.basic_utils
if "socket" not in basic_utils["gcr_ssh_agent"]:
    # hardcoded for now
    basic_utils["gcr_ssh_agent"]["socket"] = "/run/user/1000/gcr/ssh"

# renovate: datasource=github-releases depName=keepassxreboot/keepassxc
keepassxc_version = "2.8.0"
keepassxc_checksum = "3ab1bfbb422272334b48057e6bfc984c839375d9a1cd9350c4ea62ca0b55ca5f"

files.directory(
    name="Setup user bin dir",
    path=f"/home/{user}/bin",
    user=user,
    group=user,
    mode="755",
)

files.block(
    name="Source user bin and ~/.local/bin dir in bash",
    path=f"/home/{user}/.bashrc",
    marker="# {mark} ANSIBLE MANAGED BLOCK: bin of user",
    content=f'export PATH="/home/{user}/bin:/home/{user}/.local/bin:$PATH"',
    try_prevent_shell_expansion=True,
)

zsh_enabled = host.data.zsh["enabled"]
if zsh_enabled:
    files.block(
        name="Source user bin and ~/.local/bin dir in zsh",
        path=f"/home/{user}/.zshrc",
        marker="# {mark} ANSIBLE MANAGED BLOCK: bin of user",
        content=f'export PATH="/home/{user}/bin:/home/{user}/.local/bin:$PATH"',
        try_prevent_shell_expansion=True,
    )

if basic_utils["enable_direnv"]:
    apt.packages(
        name="Install direnv package",
        packages=["direnv"],
        _sudo=True,
    )

    files.block(
        name="Source direnv bash",
        path=f"/home/{user}/.bashrc",
        marker="# {mark} ANSIBLE MANAGED BLOCK: source direnv",
        content='eval "$(direnv hook bash)"',
        try_prevent_shell_expansion=True,
    )

    if zsh_enabled:
        files.block(
            name="Source direnv zsh",
            path=f"/home/{user}/.zshrc",
            marker="# {mark} ANSIBLE MANAGED BLOCK: source direnv",
            content='eval "$(direnv hook zsh)"',
            try_prevent_shell_expansion=True,
        )

gcr_ssh_agent = basic_utils["gcr_ssh_agent"]
gcr_ssh_agent_socket = gcr_ssh_agent["socket"]

flatpak.packages(
    name="Remove keepassxc flatpak",
    packages=["org.keepassxc.KeePassXC"],
    present=False,
)

files.line(
    name="Remove keepassxc flatpak Exec hack from bash aliases",
    path=f"/home/{user}/.bash_aliases",
    line="^Exec=.*org\\.keepassxc\\.KeePassXC",
    replace="",
    present=False,
)

if basic_utils["enable_keepassxc"]:
    applications_dir = f"/home/{user}/.local/share/applications"
    icon_base = f"/home/{user}/.local/share/icons/hicolor"
    icon_dir = f"{icon_base}/256x256/apps"
    desktop_file = f"{applications_dir}/org.keepassxc.KeePassXC.desktop"
    icon_file = f"{icon_dir}/keepassxc.png"

    files.directory(
        name="Ensure KeePassXC applications directory exists",
        path=applications_dir,
        user=user,
        group=user,
        mode="755",
    )
    files.directory(
        name="Ensure KeePassXC icon directory exists",
        path=icon_dir,
        user=user,
        group=user,
        mode="755",
    )

    files.directory(
        name="Ensure KeePassXC config directory exists",
        path=f"/home/{user}/.config/keepassxc",
        user=user,
        mode="775",
    )

    files.download(
        name="Download KeePassXC AppImage",
        src=f"https://github.com/keepassxreboot/keepassxc/releases/download/{keepassxc_version}/KeePassXC-{keepassxc_version}-1-x86_64.AppImage",
        dest=f"/home/{user}/bin/keepassxc",
        user=user,
        group=user,
        mode="755",
        sha256sum=keepassxc_checksum,
    )

    files.put(
        name="Install KeePassXC icon",
        src=f"{dirname_of(__file__)}/files/icons/keepassxc.png",
        dest=icon_file,
        user=user,
        group=user,
        mode="644",
    )

    files.put(
        name="Install KeePassXC desktop entry",
        src=io.StringIO(
            f"""[Desktop Entry]
Version=1.0
Type=Application
Name=KeePassXC
GenericName=Password Manager
Exec=/home/{user}/bin/keepassxc %f
TryExec=/home/{user}/bin/keepassxc
Icon=keepassxc
Terminal=false
Categories=Utility;Security;Qt;
StartupNotify=false
StartupWMClass=keepassxc
"""
        ),
        dest=desktop_file,
        user=user,
        group=user,
        mode="644",
    )

    files.block(
        name="Configure auto type in KeePassXC",
        path=f"/home/{user}/.config/keepassxc/keepassxc.ini",
        marker="# {mark} PYINFRA MANAGED BLOCK: configure auto type",
        content="""GlobalAutoTypeKey=65
GlobalAutoTypeModifiers=201326592""",
        before=True,
        after=True,
    )

    if gcr_ssh_agent["enable"]:
        files.directory(
            name="Ensure KeePassXC state directory exists",
            path=f"/home/{user}/.local/state/keepassxc",
            user=user,
            mode="775",
        )

        files.line(
            name="Add SSHAgent section to keepassxc.ini",
            path=f"/home/{user}/.local/state/keepassxc/keepassxc.ini",
            line="^\\[SSHAgent\\]",
            replace="[SSHAgent]",
            present=True,
        )

        files.block(
            name="Configure ssh-agent sock",
            path=f"/home/{user}/.local/state/keepassxc/keepassxc.ini",
            marker="# {mark} ANSIBLE MANAGED BLOCK: configure ssh-agent",
            line="^\\[SSHAgent\\]",
            after=True,
            content=f"AuthSockOverride={gcr_ssh_agent_socket}",
        )
else:
    applications_dir = f"/home/{user}/.local/share/applications"
    icon_base = f"/home/{user}/.local/share/icons/hicolor"
    desktop_file = f"{applications_dir}/org.keepassxc.KeePassXC.desktop"
    icon_file = f"{icon_base}/256x256/apps/keepassxc.png"
    appimage_file = f"/home/{user}/bin/keepassxc"

    files.file(
        name="Remove KeePassXC desktop entry",
        path=desktop_file,
        present=False,
    )
    files.file(
        name="Remove KeePassXC icon",
        path=icon_file,
        present=False,
    )
    files.file(
        name="Remove KeePassXC AppImage",
        path=appimage_file,
        present=False,
    )

server.shell(
    name="Refresh desktop and icon caches",
    commands=[
        f"update-desktop-database {applications_dir} 2>/dev/null || true",
        f"gtk-update-icon-cache -f -t {icon_base} >/dev/null 2>&1 || true",
    ],
)

if basic_utils["enable_signal"]:
    snap.package(packages=["signal-desktop"], _sudo=True)

if basic_utils["enable_ssh_config_dir"]:
    files.directory(
        name="Setup ssh config dir",
        path=f"/home/{user}/.ssh/config.d",
        user=user,
        group=user,
        mode="700",
    )

    files.template(
        name="Add ssh-config",
        src=f"{dirname_of(__file__)}/templates/ssh-config.j2",
        dest=f"/home/{user}/.ssh/config",
        user=user,
        group=user,
        mode="600",
        basic_utils=basic_utils,
    )

# if basic_utils["ssh_key"]["enable"] and basic_utils["ssh_agent"]["enable"]:
#     files.block(
#         name="Setup ssh-agent for bash",
#         path=f"/home/{user}/.bashrc",
#         marker="# {mark} ANSIBLE MANAGED BLOCK: start ssh agent",
#         content=f"""if [ -z "$(pgrep ssh-agent)" ]; then
#   rm -rf /tmp/ssh-*
#   eval $(ssh-agent -s) > /dev/null
# fi
# export SSH_AGENT_PID=$(pgrep ssh-agent)
# export SSH_AUTH_SOCK=$(find /tmp/ssh-* -name 'agent.*')
#
# if [[ ! $(ssh-add -l | grep "{basic_utils["ssh_key"]["comment"]}") ]]; then
#   ssh_key_path="$HOME/.ssh/{basic_utils["ssh_key"]["filename"]}"
#   if [[ -f "$ssh_key_path" ]]; then
#     ssh-add "$ssh_key_path"
#   fi
# fi""",
#         try_prevent_shell_expansion=True,
#     )
#
#     if zsh_enabled:
#         files.block(
#             name="Setup ssh-agent for zsh",
#             path=f"/home/{user}/.zshrc",
#             marker="# {mark} ANSIBLE MANAGED BLOCK: start ssh agent",
#             content=f"""if [ -z "$(pgrep ssh-agent)" ]; then
#   rm -rf /tmp/ssh-*
#   eval $(ssh-agent -s) > /dev/null
# fi
# export SSH_AGENT_PID=$(pgrep ssh-agent)
# export SSH_AUTH_SOCK=$(find /tmp/ssh-* -name 'agent.*')
#
# if [[ ! $(ssh-add -l | grep "{basic_utils["ssh_key"]["comment"]}") ]]; then
#   ssh_key_path="$HOME/.ssh/{basic_utils["ssh_key"]["filename"]}"
#   if [[ -f "$ssh_key_path" ]]; then
#     ssh-add "$ssh_key_path"
#   fi
# fi""",
#             try_prevent_shell_expansion=True,
#         )

if gcr_ssh_agent["enable"]:
    ssh_key_path = f"/home/{user}/.ssh/{basic_utils['ssh_key']['filename']}"
    ssh_key_exists = host.get_fact(File, ssh_key_path)

    # not tested yet
    if not ssh_key_exists:
        import secrets
        import string

        alphabet = string.ascii_letters + string.digits
        password = "".join(secrets.choice(alphabet) for i in range(32))

        server.shell(
            name="Create ssh-key",
            commands=[f'ssh-keygen -f {ssh_key_path} -C "{basic_utils["ssh_key"]["comment"]}" -N "{password}"'],
        )

        server.shell(
            name="Add ssh-key to ssh-agent on login via secret-tool",
            commands=[
                f'secret-tool store --label="Unlock ssh key {basic_utils["ssh_key"]["filename"]}" unique ssh-store:/home/{user}/.ssh/{basic_utils["ssh_key"]["filename"]}'
            ],
            _stdin=password,
        )

    files.block(
        name="Setup gcr-ssh-agent for bash",
        path=f"/home/{user}/.bashrc",
        marker="# {mark} ANSIBLE MANAGED BLOCK: start gcr ssh agent",
        content=f"""export SSH_AUTH_SOCK={gcr_ssh_agent_socket}

if [[ ! $(ssh-add -l | grep "{basic_utils["ssh_key"]["comment"]}") ]]; then
  ssh_key_path="$HOME/.ssh/{basic_utils["ssh_key"]["filename"]}"
  if [[ -f "$ssh_key_path" ]]; then
    ssh-add "$ssh_key_path"
  fi
fi""",
        try_prevent_shell_expansion=True,
    )

    if zsh_enabled:
        files.block(
            name="Setup gcr-ssh-agent for zsh",
            path=f"/home/{user}/.zshrc",
            marker="# {mark} ANSIBLE MANAGED BLOCK: start gcr ssh agent",
            content=f"""export SSH_AUTH_SOCK={gcr_ssh_agent_socket}

if [[ ! $(ssh-add -l | grep "{basic_utils["ssh_key"]["comment"]}") ]]; then
  ssh_key_path="$HOME/.ssh/{basic_utils["ssh_key"]["filename"]}"
  if [[ -f "$ssh_key_path" ]]; then
    ssh-add "$ssh_key_path"
  fi
fi""",
            try_prevent_shell_expansion=True,
        )

if basic_utils["enable_java"]:
    """TODO: install skdman
    - name: check if sdkman is installed
  when: basic_utils.enable_java | default(false)
  ansible.builtin.stat:
    path: ~/.sdkman
  register: basic_utils__sdkman

- name: install sdkman # noqa command-instead-of-module
  when: (basic_utils.enable_java | default(false)) and (basic_utils__sdkman.stat.exists is false)
  ansible.builtin.shell: |
    curl -s https://get.sdkman.io | bash
    """

    files.block(
        name="Add sdkman to .bashrc",
        path=f"/home/{user}/.bashrc",
        marker="# {mark} ANSIBLE MANAGED BLOCK: sdkman-init",
        content="""export SDKMAN_DIR="$HOME/.sdkman"
[[ -s "$HOME/.sdkman/bin/sdkman-init.sh" ]] && source "$HOME/.sdkman/bin/sdkman-init.sh\"""",
        try_prevent_shell_expansion=True,
    )

    if zsh_enabled:
        files.block(
            name="Add sdkman to .zshrc",
            path=f"/home/{user}/.zshrc",
            marker="# {mark} ANSIBLE MANAGED BLOCK: sdkman-init",
            content="""export SDKMAN_DIR="$HOME/.sdkman"
[[ -s "$HOME/.sdkman/bin/sdkman-init.sh" ]] && source "$HOME/.sdkman/bin/sdkman-init.sh\"""",
            try_prevent_shell_expansion=True,
        )

if basic_utils["enable_flutter"]:
    fvm_flutter_dir = host.get_fact(Directory, f"/home/{user}/.fvm_flutter")

    # renovate: datasource=github-releases depName=leoafarias/fvm
    fvm_version = "4.3.3"

    server.shell(
        name="Install fvm",
        commands=f"""
curl -fsSL https://raw.githubusercontent.com/leoafarias/fvm/refs/tags/{fvm_version}/scripts/install.sh |  bash -s -- {fvm_version}
rm -rf /usr/local/bin/fvm
mv /root/.fvm_flutter /home/{user}/.fvm_flutter
chown -R {user}:{user} /home/{user}/.fvm_flutter
""",
        _if=lambda: fvm_flutter_dir is None,
    )

    files.block(
        name="Add fvm to path for bash",
        path=f"/home/{user}/.bashrc",
        marker="# {mark} ANSIBLE MANAGED BLOCK: add fvm to PATH",
        content=f'export PATH="/home/{user}/.fvm_flutter/bin:$PATH"',
        try_prevent_shell_expansion=True,
    )

    if zsh_enabled:
        files.block(
            name="Add fvm to path for zsh",
            path=f"/home/{user}/.zshrc",
            marker="# {mark} ANSIBLE MANAGED BLOCK: add fvm to PATH",
            content=f'export PATH="/home/{user}/.fvm_flutter/bin:$PATH"',
            try_prevent_shell_expansion=True,
        )

    """
    TODO
    - name: install android studio
      become: true
      community.general.snap:
        name:
          - android-studio
        classic: true
    """

    server.user(
        name=f"Add {user} to kvm group",
        user=user,
        groups=["kvm"],
        append=True,
        _sudo=True,
    )

    """
    SETUP proxies

    - name: add dart proxy
      ansible.builtin.template:
        src: "dart-proxy.j2"
        dest: "~/bin/dart"
        mode: "u=rwx,go=rx"

    - name: add flutter proxy
      ansible.builtin.template:
        src: "flutter-proxy.j2"
        dest: "~/bin/flutter"
        mode: "u=rwx,go=rx"
   """


if basic_utils["enable_openvpn_config_import_network_manager"]:
    apt.packages(
        name="Install openvpn packages",
        packages=["network-manager-openvpn", "network-manager-openvpn-gnome"],
        update=True,
        _sudo=True,
    )

if basic_utils["enable_zoom"]:
    local.include(f"{DEPLOYS_DIR}/flatpak/deploy.py")
    flatpak.packages(packages=["us.zoom.Zoom"])


if basic_utils["enable_go"]:
    local.include(f"{DEPLOYS_DIR}/homebrew/deploy.py")
    goenv_bin = f"{HOMEBREW_BIN}/goenv"

    server.shell(
        name="Install goenv via brew",
        commands=[user_brew_bin(user) + " install goenv"],
        _if=lambda: host.get_fact(File, goenv_bin) is None,
    )

    files.block(
        name="Setup goenv for bash",
        path=f"/home/{user}/.bashrc",
        marker="# {mark} ANSIBLE MANAGED BLOCK: add goenv",
        content=f"""\
export GOENV_ROOT="$HOME/.goenv"
eval "$({HOMEBREW_BIN}/goenv init -)"\
""",
        try_prevent_shell_expansion=True,
    )

    if zsh_enabled:
        files.block(
            name="Setup goenv for zsh",
            path=f"/home/{user}/.zshrc",
            marker="# {mark} ANSIBLE MANAGED BLOCK: add goenv",
            content=f"""\
export GOENV_ROOT="$HOME/.goenv"
export PATH="$GOENV_ROOT/bin:$PATH"
eval "$({HOMEBREW_BIN}/goenv init -)"\
""",
            try_prevent_shell_expansion=True,
        )

"""
TODO
- name: Add setup for bat
  when: "'bat' in ansible_facts.packages"
  block:
    - name: Create a symbolic link for bat
      ansible.builtin.file:
        src: "/usr/bin/batcat"
        dest: "/home/{{ user }}/bin/bat"
        state: link
"""
