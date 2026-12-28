"""S3 hello world on either emulator.

Usage: python src/s3_example.py [floci|aws-emulator]
"""
import sys

from emulator_config import EMULATORS, make_client

BUCKET = "hospital-test-bucket"
KEY = "note2.txt"


def main(emulator: str) -> None:
    s3 = make_client("s3", emulator)
    print(f"== Using {emulator} ==")

    if BUCKET not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
        s3.create_bucket(Bucket=BUCKET)
        print(f"Created bucket: {BUCKET}")

    s3.put_object(Bucket=BUCKET, Key=KEY, Body=b"Synthetic patient note: sore throat since yesterday.")
    for obj in s3.list_objects_v2(Bucket=BUCKET).get("Contents", []):
        print(f"  in bucket: {obj['Key']} ({obj['Size']} bytes)")
    print("Read back:", s3.get_object(Bucket=BUCKET, Key=KEY)["Body"].read().decode())


if __name__ == "__main__":
    chosen = sys.argv[1] if len(sys.argv) > 1 else "floci"
    if chosen not in EMULATORS:
        sys.exit(f"Usage: s3_example.py [{'|'.join(EMULATORS)}]")
    main(chosen)
