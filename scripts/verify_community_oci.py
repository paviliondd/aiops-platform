"""Verify both Community image platforms and their embedded SPDX documents."""
import argparse
import hashlib
import json
import re
import tarfile
from contextlib import contextmanager
from pathlib import Path

PLATFORMS = {"linux/amd64", "linux/arm64"}
SPDX_PREDICATE = "https://spdx.dev/Document"


class OciArchive:
    def __init__(self, tar):
        self.tar = tar
        self.verified = set()

    @contextmanager
    def open_file(self, name, size=None):
        member = self.tar.getmember(name)
        if not member.isfile() or (size is not None and member.size != size):
            raise ValueError(f"Invalid OCI file or size: {name}")
        with self.tar.extractfile(member) as file:
            yield file

    def verify_blob(self, descriptor):
        digest = descriptor["digest"]
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError("Unsupported OCI digest")
        checksum = digest[7:]
        name = f"blobs/sha256/{checksum}"
        size = descriptor["size"]
        if (digest, size) not in self.verified:
            with self.open_file(name, size) as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != checksum:
                    raise ValueError(f"OCI blob digest mismatch: {digest}")
            self.verified.add((digest, size))
        return name

    def read_json(self, name):
        with self.open_file(name) as file:
            return json.load(file)

    def blob_json(self, descriptor):
        return self.read_json(self.verify_blob(descriptor))


def inspect_archive(archive):
    with tarfile.open(archive, "r:*") as tar:
        oci = OciArchive(tar)
        if oci.read_json("oci-layout")["imageLayoutVersion"] != "1.0.0":
            raise ValueError("Unsupported OCI archive version")
        descriptors = oci.read_json("index.json")["manifests"]
        if len(descriptors) == 1 and descriptors[0]["mediaType"] == "application/vnd.oci.image.index.v1+json":
            descriptors = oci.blob_json(descriptors[0])["manifests"]
        releases, sboms = {}, {}
        for descriptor in descriptors:
            document = oci.blob_json(descriptor)
            platform = descriptor.get("platform", {})
            platform_name = f"{platform.get('os')}/{platform.get('architecture')}"
            if platform_name == "unknown/unknown":
                annotations = descriptor.get("annotations", {})
                subject = document.get("subject", {}).get("digest") or annotations.get("vnd.docker.reference.digest")
                if not subject:
                    raise ValueError("Attestation is missing a reference to its image")
                oci.verify_blob(document["config"])
                for layer in document["layers"]:
                    oci.verify_blob(layer)
                    if layer["mediaType"] != "application/vnd.in-toto+json":
                        continue
                    statement = oci.blob_json(layer)
                    if statement.get("predicateType") != SPDX_PREDICATE:
                        continue
                    if not any(item.get("digest", {}).get("sha256") == subject.removeprefix("sha256:")
                               for item in statement.get("subject", [])):
                        raise ValueError("SPDX statement does not refer to its image manifest")
                    predicate = statement["predicate"]
                    if not str(predicate.get("spdxVersion", "")).startswith("SPDX-") or not predicate.get("packages"):
                        raise ValueError("Invalid or empty SPDX document")
                    if subject in sboms:
                        raise ValueError("Duplicate SPDX document for one image platform")
                    sboms[subject] = predicate
                continue

            if platform_name not in PLATFORMS or platform_name in releases:
                raise ValueError(f"Unexpected or duplicate image platform: {platform_name}")
            config = oci.blob_json(document["config"])
            if (config.get("os"), config.get("architecture")) != (platform.get("os"), platform.get("architecture")):
                raise ValueError(f"Image configuration does not match its platform: {platform_name}")
            for layer in document["layers"]:
                oci.verify_blob(layer)
            releases[platform_name] = descriptor["digest"]

        if set(releases) != PLATFORMS or set(releases.values()) != set(sboms):
            raise ValueError("Both Community platforms must have exactly one SPDX document")
    return {platform: (digest, sboms[digest]) for platform, digest in releases.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sbom-dir", type=Path)
    args = parser.parse_args()
    try:
        images = inspect_archive(args.archive)
    except (ValueError, KeyError, tarfile.TarError) as error:
        parser.exit(1, f"{args.archive.name}: {error}\n")
    for platform, (digest, spdx) in sorted(images.items()):
        print(f"{args.archive.name} {platform}: {digest} · {len(spdx['packages'])} SPDX packages")
        if args.sbom_dir:
            args.sbom_dir.mkdir(parents=True, exist_ok=True)
            basename = args.archive.name.removesuffix(".oci.tar")
            filename = f"{basename}-{platform.replace('/', '-')}.spdx.json"
            (args.sbom_dir / filename).write_text(json.dumps(spdx, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
