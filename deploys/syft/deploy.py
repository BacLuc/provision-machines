from pyinfra import host

from operations.github_release_binary import github_release_binary

# renovate: datasource=github-releases depName=anchore/syft
syft_version = "1.58.0"
syft_checksum = "13015b73402eaea5fb8eb3d681b8f7e687a1eb430d9a29e98cdb53c5d47affbc"

syft = host.data.syft

if syft["enabled"]:
    github_release_binary(
        url=f"https://github.com/anchore/syft/releases/download/v{syft_version}/syft_{syft_version}_linux_amd64.tar.gz",
        binary_name="syft",
        checksum=syft_checksum,
    )
