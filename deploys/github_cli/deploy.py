from pyinfra import host

from operations.github_release_binary import github_release_binary

github_cli = host.data.github_cli

if github_cli["enabled"]:
    # renovate: datasource=github-releases depName=cli/cli
    gh_version = "2.106.1"
    gh_checksum = "d7c84653fee9e492ca7da25ba8619635e9d7b6d6d7ce3f1f0e0dea67bb61675c"

    github_release_binary(
        url=f"https://github.com/cli/cli/releases/download/v{gh_version}/gh_{gh_version}_linux_amd64.tar.gz",
        binary_name="gh",
        checksum=gh_checksum,
        strip_components=2,
    )
