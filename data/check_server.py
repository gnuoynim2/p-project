"""
학과 서버(ceprj3)에서 딥러닝을 돌릴 수 있는지 1분 안에 확인합니다. 아무것도 설치하거나 지우지 않습니다.

  python check_server.py          # 또는 python3 check_server.py

확인하는 것
  1) 필요한 패키지가 설치돼 있나 (torch, numpy, pandas, scikit-learn, lightgbm, matplotlib)
  2) torch 가 GPU 를 보나 (CUDA 판인지, GPU 이름·메모리)
  3) 지금 GPU 를 다른 팀이 쓰고 있나 (nvidia-smi)
  4) GPU 에서 실제로 작은 계산이 되나 (몇 초, 끝나면 바로 메모리 반납)
  5) 학습 자료 data/train_wholesale.csv.gz 가 있나
마지막 줄에 '다음에 할 일'을 알려 줍니다.
"""
import importlib, os, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEED = [("torch", "torch"), ("numpy", "numpy"), ("pandas", "pandas"), ("sklearn", "scikit-learn"),
        ("lightgbm", "lightgbm"), ("matplotlib", "matplotlib")]
todo = []

print(f"python {sys.version.split()[0]} · {sys.executable}")
print(f"CUDA_VISIBLE_DEVICES = {os.environ.get('CUDA_VISIBLE_DEVICES', '(지정 안 함)')}\n")

print("[1] 패키지")
missing = []
for mod, pip in NEED:
    try:
        m = importlib.import_module(mod)
        print(f"  OK  {pip:13s} {getattr(m, '__version__', '?')}")
    except Exception as e:                       # ImportError 말고 다른 오류(버전 충돌 등)도 잡음
        print(f"  없음 {pip:13s} ({type(e).__name__}: {str(e)[:80]})")
        missing.append(pip)
if missing:
    must = [p for p in missing if p in ("torch", "numpy", "pandas")]
    todo.append(f"서버관리 학생에게 설치 요청: {' '.join(missing)}"
                + (" (torch 는 CUDA 판)" if "torch" in missing else "")
                + ("" if must else "  — 딥러닝만이면 없어도 됨 (비교표·그림에만 필요)"))

print("\n[2] torch 와 GPU")
gpu_ok = False
try:
    import torch
    print(f"  torch {torch.__version__} · CUDA 빌드 {torch.version.cuda or '없음 (CPU 판)'}")
    if torch.cuda.is_available():
        for i in range(torch.cuda.device_count()):
            p = torch.cuda.get_device_properties(i)
            print(f"  GPU {i}: {p.name} · {p.total_memory / 2**30:.1f}GB")
        gpu_ok = True
    else:
        print("  GPU 안 보임")
        if torch.version.cuda is None:
            todo.append("torch 가 CPU 판입니다 → CUDA 판 torch 설치 요청")
        else:
            todo.append("torch 는 CUDA 판인데 GPU 가 안 보임 → CUDA_VISIBLE_DEVICES 값 확인, 안 되면 조교 문의")
except ImportError:
    print("  torch 없음")

print("\n[3] nvidia-smi (지금 GPU 를 쓰는 프로세스)")
if shutil.which("nvidia-smi"):
    r = subprocess.run(["nvidia-smi", "--query-gpu=index,name,memory.used,memory.total,utilization.gpu",
                        "--format=csv,noheader"], capture_output=True, text=True)
    print("  " + (r.stdout.strip().replace("\n", "\n  ") or r.stderr.strip()))
    r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader"],
                       capture_output=True, text=True)
    apps = [x for x in r.stdout.strip().splitlines() if x.strip()]
    print("  사용 중인 프로세스: " + (", ".join(apps) if apps else "없음 (비어 있음)"))
    if apps:
        todo.append("GPU 를 누가 쓰는 중 → 끝날 때까지 기다리거나 조교와 협의")
else:
    print("  nvidia-smi 없음")

if gpu_ok:
    print("\n[4] GPU 작은 계산 시험")
    try:
        t0 = time.time()
        x = torch.randn(2048, 2048, device="cuda")
        y = (x @ x).sum().item()
        lstm = torch.nn.LSTM(22, 64, 2, batch_first=True).cuda()
        lstm(torch.randn(512, 60, 22, device="cuda"))
        torch.cuda.synchronize()
        print(f"  OK  행렬곱·LSTM 한 번 {time.time() - t0:.2f}초 (값 {y:.1f})")
        del x, lstm
        torch.cuda.empty_cache()
        print("  GPU 메모리 반납 완료")
    except Exception as e:
        print(f"  실패: {type(e).__name__}: {str(e)[:200]}")
        todo.append("GPU 계산 실패 → 위 오류를 조교에게 전달")
        gpu_ok = False

print("\n[5] 학습 자료")
f = HERE / "data" / "train_wholesale.csv.gz"
if f.exists():
    print(f"  OK  {f} ({f.stat().st_size / 2**20:.0f}MB)")
else:
    print(f"  없음 {f}")
    todo.append("PC 의 data/train_wholesale.csv.gz 를 이 폴더의 data/ 에 올리기 (VS Code 탐색기에 끌어다 놓기)")
du = shutil.disk_usage(HERE)
print(f"  남은 디스크 {du.free / 2**30:.0f}GB")

print("\n" + "=" * 60)
if todo:
    print("다음에 할 일:")
    for x in todo:
        print("  - " + x)
else:
    print("준비 완료. 실행:")
print("  " + ("" if gpu_ok else "(GPU 준비 전이면 CPU 로 돌아감) ")
      + "python compare_deep.py --arch lstm --fast   → 잘 되면 --fast 빼고 lstm, transformer 순서로")
