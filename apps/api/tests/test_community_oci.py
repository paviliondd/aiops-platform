import hashlib
import io
import json
from pathlib import Path
import runpy
import tarfile

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/verify_community_oci.py"
inspect_archive = runpy.run_path(SCRIPT)["inspect_archive"]


def make_archive(path, *, platforms=("amd64", "arm64"), corrupt=False, omit_sbom=False, wrong_subject=False):
    image_manifest = "application/vnd.oci.image.manifest.v1+json"
    with tarfile.open(path, "w") as tar:
        def write(name, contents):
            entry = tarfile.TarInfo(name)
            entry.size = len(contents)
            tar.addfile(entry, io.BytesIO(contents))

        def blob(doc, media_type, *, invalid_digest=False):
            content = json.dumps(doc).encode()
            checksum = hashlib.sha256(content).hexdigest() if not invalid_digest else "0" * 64
            write(f"blobs/sha256/{checksum}", content)
            return {"digest": f"sha256:{checksum}", "size": len(content), "mediaType": media_type}

        entries = []
        for architecture in platforms:
            platform = {"os": "linux", "architecture": architecture}
            config = blob(platform, "application/vnd.oci.image.config.v1+json",
                          invalid_digest=corrupt and architecture == "amd64")
            image = blob({"config": config, "layers": []}, image_manifest)
            entries.append({**image, "platform": platform})
            if omit_sbom and architecture == "arm64":
                continue
            statement = blob({
                "predicateType": "https://spdx.dev/Document",
                "subject": [{"digest": {"sha256": "1" * 64 if wrong_subject else image["digest"][7:]}}],
                "predicate": {"spdxVersion": "SPDX-2.3", "packages": [{"name": "fixture"}]},
            }, "application/vnd.in-toto+json")
            attestation = blob({"config": config, "subject": image, "layers": [statement]}, image_manifest)
            entries.append({**attestation, "platform": {"os": "unknown", "architecture": "unknown"}})
        index = blob({"manifests": entries}, "application/vnd.oci.image.index.v1+json")
        write("index.json", json.dumps({"manifests": [index]}).encode())
        write("oci-layout", b'{"imageLayoutVersion":"1.0.0"}')


def test_verifies_both_image_platforms(tmp_path):
    archive = tmp_path / "image.oci.tar"
    make_archive(archive)
    report = inspect_archive(archive)
    assert set(report) == {"linux/amd64", "linux/arm64"}
    assert report["linux/amd64"][1]["packages"] == [{"name": "fixture"}]


@pytest.mark.parametrize(("configuration", "message"), [
    ({"platforms": ("amd64",)}, "Both Community platforms"),
    ({"omit_sbom": True}, "Both Community platforms"),
    ({"corrupt": True}, "OCI blob digest mismatch"),
    ({"wrong_subject": True}, "SPDX statement does not refer"),
])
def test_rejects_incomplete_or_changed_archive(tmp_path, configuration, message):
    archive = tmp_path / "image.oci.tar"
    make_archive(archive, **configuration)
    with pytest.raises(ValueError, match=message):
        inspect_archive(archive)
