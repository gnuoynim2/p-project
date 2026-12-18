import argparse
import hashlib
import json
import shutil

from pathlib import Path


FILES = {
    "prediction_db.csv",
    "model_score_db.csv",
    "series_mapping.csv"
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    source = Path(args.source).resolve()
    output = Path(args.output).resolve()

    if output.exists():
        raise FileExistsError(output)

    manifest_bytes = (
        source / "manifest.json"
    ).read_bytes()

    manifest = json.loads(manifest_bytes)

    if set(manifest["files"]) != FILES:
        raise ValueError("Export 파일 구성 불일치")

    verified = {}
    original_hashes = {}

    for name in sorted(FILES):

        raw = (source / name).read_bytes()

        original_hashes[name] = sha256(raw)

        expected = manifest["files"][name]["sha256"]

        lf = raw.replace(b"\r\n", b"\n")
        crlf = lf.replace(b"\n", b"\r\n")

        candidates = [
            ("ORIGINAL", raw),
            ("LF", lf),
            ("CRLF", crlf)
        ]

        for mode, data in candidates:

            if sha256(data) == expected:

                verified[name] = data

                print(
                    f"[OK] {name}: {mode}"
                )

                break

        else:
            raise ValueError(
                f"원본 해시 복원 실패: {name}"
            )

    output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp = output.with_name(
        output.name + ".tmp"
    )

    temp.mkdir()

    try:

        for name, data in verified.items():

            path = temp / name
            path.write_bytes(data)

            if sha256(path.read_bytes()) != (
                manifest["files"][name]["sha256"]
            ):
                raise ValueError(
                    f"복원 파일 검증 실패: {name}"
                )

        (temp / "manifest.json").write_bytes(
            manifest_bytes
        )

        for name, expected in original_hashes.items():

            if sha256(
                (source / name).read_bytes()
            ) != expected:
                raise ValueError(
                    f"원본 파일 변경 감지: {name}"
                )

        if (
            source / "manifest.json"
        ).read_bytes() != manifest_bytes:
            raise ValueError("원본 manifest 변경 감지")

        temp.rename(output)

    except BaseException:

        shutil.rmtree(temp)
        raise

    print("\n[OK] Export 원본 복원 완료")
    print("[OK] 원본 CSV 변경 없음")
    print("[OK] manifest 변경 없음")
    print("[OK] 모든 SHA256 일치")
    print("출력 경로:", output)


if __name__ == "__main__":
    main()
