"""
딥러닝 시계열 모델: LSTM · Transformer (계획표 4번 "지난 60일치 숫자 줄을 통째로 받는다")

  pip install torch                                         # 처음 한 번 (Windows 는 CPU 판, 약 200MB)
  python compare_deep.py --arch lstm                        # LSTM  (CPU 로 10~30분)
  python compare_deep.py --arch transformer                 # Transformer (CPU 로 20~60분)
  python compare_deep.py --arch lstm --fast                 # 빠른 시험 (품목 10개, 2번만 학습)
  학과 서버 GPU:  export CUDA_VISIBLE_DEVICES=0  뒤에  python compare_deep.py --arch lstm --device cuda
                  (--device auto 가 기본: GPU 가 보이면 GPU, 없으면 CPU. 다른 팀이 GPU 를 쓰는 중이면 멈춤 → --share 로 무시)
  python compare_models.py --deep results_compare/deep_lstm.csv results_compare/deep_transformer.csv
                                                            # 다른 모델과 같은 행·같은 채점으로 비교

입력: 품목마다 '가격이 관측된 날' 기준 지난 60번의 관측(주말·휴장 빼고, 달력으로 약 2.5~3개월) × 신호 22개 (오늘 포함)
  가격      오늘 대비 그날 도매가 log 비율, 하루 변화(ret1), 7일 변화(ret7), 소매가 7일 변화
  가락시장  반입량 3일/28일 차이, 반입량 7일 변화, 경락 단가 3일 변화, 경락가/도매가 비율
  날씨      산지 기온·강수 평년 차, 산지 서리·폭염 일수, 전국 기온 평년 차
  달력      날짜(sin·cos), 설·추석까지 남은 날, 김장철
  표시      그날 관측 있음, 소매가 있음, 가락시장 자료 있음, 산지 날씨 있음 (2018 이전은 정산정보가 없음)
  + 품목·부류 임베딩
  숫자 신호는 학습 기간(≤2023) 평균·표준편차로 표준화, 빈칸은 0 (+ 위 '있음' 표시)
출력: 10개 기간(1~7·14·21·28일)의 log(h일 뒤 가격 ÷ 오늘 가격) 를 한 번에. 손실은 절대 오차(L1)
기간: 학습 ≤2023 · 검증 2024 로 조기 종료 · 시험 2025~ (train_model.py 와 같음, 정답이 기간 밖이면 손실에서 뺌)
구조
  lstm:        LSTM 2층(은닉 64) 이 하루씩 순서대로 읽고 마지막 상태로 예측
  transformer: 날짜 위치 임베딩 + 인코더 2층(d=64, 머리 4개) 이 60일 중 중요한 날에 주목(attention)
결과: results_compare/deep_<arch>.csv (series_id, date, h, model, pred = 예측 log 변화)
"""
import argparse, sys, time, warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import train_model as tm  # noqa: E402

L = 60
H = tm.ALL_H
NUM = ["ret1", "ret7", "o_ret7", "q3_gap", "q7_chg", "kprice3_ret3", "kp_ratio",
       "ow_t7_anom", "ow_rain28_anom", "ow_frost28", "ow_heat28", "nat_t7_anom",
       "doy_sin", "doy_cos", "days_to_seol", "days_to_chuseok", "kimjang"]
FLAGS = [("소매가 있음", "o_ret7"), ("가락시장 있음", "q3_gap"), ("산지 날씨 있음", "ow_t7_anom")]


def build(t, train_rows):
    """품목별로 날짜순 정렬한 신호 표(G)와, 각 행의 지난 60일 위치(idx)."""
    X = t[NUM].astype(float).replace([np.inf, -np.inf], np.nan)
    tr = train_rows
    lo, hi = X[tr].quantile(0.005), X[tr].quantile(0.995)
    X = X.clip(lo, hi, axis=1)
    mu, sd = X[tr].mean().fillna(0), X[tr].std().replace(0, 1).fillna(1)
    Z = ((X - mu) / sd).fillna(0).to_numpy(np.float32)
    flags = np.column_stack([t[c].notna().to_numpy(np.float32) for _, c in FLAGS])
    logp = np.log(t["price"].to_numpy(np.float64)).astype(np.float32)[:, None]
    obs = np.ones((len(t), 1), np.float32)
    feats = np.concatenate([logp, Z, flags, obs], axis=1)        # 0번 열 = log 가격 (배치에서 오늘 대비로 바꿈)
    blocks, idx = [], np.zeros((len(t), L), np.int64)
    off = 0
    for sid, g in t.groupby("sid", sort=False):
        n = len(g)
        blocks.append(np.zeros((L - 1, feats.shape[1]), np.float32))
        blocks.append(feats[g.index.to_numpy()])
        start = off + np.arange(n)                               # 패딩 L-1 줄 뒤에 시작
        idx[g.index.to_numpy()] = start[:, None] + np.arange(L)[None, :]
        off += L - 1 + n
    G = np.concatenate(blocks, axis=0)
    return t, G, idx


def gpu_others():
    """nvidia-smi 로 지금 GPU 를 쓰는 다른 프로세스 (pid, MiB). nvidia-smi 가 없으면 None."""
    import os, subprocess
    try:
        r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    rows = [x.split(",") for x in r.stdout.strip().splitlines() if x.strip()]
    return [(p.strip(), m.strip()) for p, m in rows if p.strip() != str(os.getpid())]


def pick_device(torch, want, share):
    import os
    if want == "cpu" or (want == "auto" and not torch.cuda.is_available()):
        if want == "auto":
            print("  GPU 없음 → CPU 로 학습 (torch.cuda.is_available() = False)")
        return torch.device("cpu")
    if not torch.cuda.is_available():
        sys.exit("--device cuda 인데 GPU 가 안 보입니다. torch 가 CUDA 판인지 확인: python -c \"import torch;print(torch.__version__, torch.version.cuda)\"")
    vis = os.environ.get("CUDA_VISIBLE_DEVICES")
    print(f"  GPU: {torch.cuda.get_device_name(0)} · CUDA_VISIBLE_DEVICES={vis if vis is not None else '(지정 안 함)'}")
    if vis is None:
        print("  ※ 학과 서버에서는 배정된 GPU 번호를 먼저 지정하세요:  export CUDA_VISIBLE_DEVICES=0")
    others = gpu_others()
    if others:
        print("  지금 GPU 를 쓰는 다른 프로세스: " + ", ".join(f"pid {p} ({m}MiB)" for p, m in others))
        if not share:
            sys.exit("  다른 팀이 쓰는 중일 수 있어 멈춥니다. 끝난 뒤 다시 하거나, 조교와 협의 후 --share 를 붙이세요.")
    torch.backends.cudnn.benchmark = True
    return torch.device("cuda")


def free_gpu(torch, dev, net, opt):
    if dev.type != "cuda":
        return
    net.to("cpu"); opt.state.clear()                                 # 모델·옵티마이저 값을 GPU 에서 내림
    import gc
    gc.collect(); torch.cuda.empty_cache()
    print(f"  GPU 메모리 반납 (사용 중 {torch.cuda.memory_allocated() / 2**20:.0f}MiB)")


def main():
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", choices=["lstm", "transformer"], default="lstm")
    ap.add_argument("--fast", action="store_true", help="빠른 시험: 품목 10개, 2번만 학습")
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--patience", type=int, default=3)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--threads", type=int, default=0, help="CPU 스레드 수 (0 = 자동)")
    ap.add_argument("--out", default=str(HERE / "results_compare"))
    ap.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto",
                    help="auto = GPU 가 보이면 GPU, 아니면 CPU")
    ap.add_argument("--share", action="store_true", help="다른 프로세스가 GPU 를 쓰고 있어도 실행")
    a = ap.parse_args()
    try:
        import torch
        import torch.nn as nn
    except ImportError:
        sys.exit("PyTorch 가 없습니다:  pip install torch")
    torch.manual_seed(a.seed); np.random.seed(a.seed)
    if a.threads:
        torch.set_num_threads(a.threads)
    dev = pick_device(torch, a.device, a.share)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    name = {"lstm": "LSTM", "transformer": "Transformer"}[a.arch]

    print(f"[{name}] 장치: {dev} · 데이터 읽는 중…")
    t = pd.read_csv(tm.DATA / "train_wholesale.csv.gz", parse_dates=["date"], low_memory=False)
    t = t[t["price"] > 0].reset_index(drop=True).copy()
    if a.fast:
        keep = t.groupby("sid").size().sort_values(ascending=False).index[:10]
        t = t[t["sid"].isin(keep)].reset_index(drop=True)
        a.epochs = min(a.epochs, 2)
    miss = [c for c in NUM if c not in t.columns]
    if miss:
        sys.exit(f"학습 표에 신호가 없습니다: {miss} (version_4 이후 build_dataset.py 로 만든 표가 필요)")

    t = t.sort_values(["sid", "date"]).reset_index(drop=True)          # 품목별 날짜순 (지난 60일 = 바로 앞 60줄)
    first_tr = (t["date"] + pd.Timedelta(days=min(H))) <= tm.TRAIN_END
    t, G, idx = build(t, first_tr)

    Y = np.zeros((len(t), len(H)), np.float32)
    Mtr = np.zeros_like(Y, dtype=bool); Mva = np.zeros_like(Mtr)
    for j, h in enumerate(H):
        y = t[f"y{h}"]
        tgt = t["date"] + pd.Timedelta(days=h)
        ok = y.notna() & (y > 0)
        with np.errstate(divide="ignore", invalid="ignore"):
            Y[:, j] = np.nan_to_num(np.log(y / t["price"]).to_numpy(np.float32)) * 10.0   # 크기 맞추기
        Mtr[:, j] = (ok & (tgt <= tm.TRAIN_END)).to_numpy()
        Mva[:, j] = (ok & (t["date"] > tm.TRAIN_END) & (tgt <= tm.VALID_END)).to_numpy()
    tr_rows, va_rows = Mtr.any(1), Mva.any(1)
    sid_codes = t["sid"].astype("category").cat.codes.to_numpy(np.int64)
    cat_codes = t["category"].astype("category").cat.codes.to_numpy(np.int64)
    k = G.shape[1]
    print(f"  {len(t):,}행 · 시계열 {t['sid'].nunique()}개 · 입력 {L}일 × 신호 {k}개 · 학습 {tr_rows.sum():,} · 검증 {va_rows.sum():,}행")

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            d = 64
            if a.arch == "lstm":
                self.enc = nn.LSTM(k, d, num_layers=2, batch_first=True, dropout=0.1)
            else:
                self.proj = nn.Linear(k, d)
                self.pos = nn.Parameter(torch.zeros(1, L, d))
                layer = nn.TransformerEncoderLayer(d, nhead=4, dim_feedforward=128, dropout=0.1, batch_first=True)
                self.enc = nn.TransformerEncoder(layer, num_layers=2)
            self.sid = nn.Embedding(int(sid_codes.max()) + 1, 8)
            self.cat = nn.Embedding(int(cat_codes.max()) + 1, 4)
            self.head = nn.Sequential(nn.Linear(d + 12, 128), nn.ReLU(), nn.Dropout(0.1), nn.Linear(128, len(H)))

        def forward(self, s, i, c):
            if a.arch == "lstm":
                _, (hn, _) = self.enc(s)
                z = hn[-1]
            else:
                pad = s[:, :, -1] == 0                               # 관측 없는 패딩 날은 주목하지 않음
                z = self.enc(self.proj(s) + self.pos, src_key_padding_mask=pad)[:, -1]
            return self.head(torch.cat([z, self.sid(i), self.cat(c)], 1))

    nb = dev.type == "cuda"

    def gpu(x):
        return torch.from_numpy(x).to(dev, non_blocking=nb)

    def batch(b):
        s = G[idx[b]].copy()                                         # (B, 60, k)
        s[:, :, 0] = np.where(s[:, :, -1] > 0, s[:, :, 0] - s[:, -1:, 0], 0) * 5.0   # 오늘 대비 log 가격
        return gpu(s), gpu(sid_codes[b]), gpu(cat_codes[b])

    def loop(rows, shuffle):
        ix = np.flatnonzero(rows)
        if shuffle:
            np.random.shuffle(ix)
        for p in range(0, len(ix), a.batch):
            yield ix[p:p + a.batch]

    net = Net().to(dev)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)

    def val_loss():
        net.eval(); tot = cnt = 0.0
        with torch.no_grad():
            for b in loop(va_rows, False):
                m = gpu(Mva[b]).float()
                tot += float((torch.abs(net(*batch(b)) - gpu(Y[b])) * m).sum()); cnt += float(m.sum())
        return tot / max(cnt, 1)

    best, state, bad = np.inf, None, 0
    for ep in range(1, a.epochs + 1):
        net.train(); e0 = time.time()
        for b in loop(tr_rows, True):
            m = gpu(Mtr[b]).float()
            loss = (torch.abs(net(*batch(b)) - gpu(Y[b])) * m).sum() / m.sum().clamp(min=1)
            opt.zero_grad(); loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
        v = val_loss()
        print(f"  {ep}번째 학습: 검증 오차(L1×10) {v:.4f} · {time.time() - e0:.0f}초")
        if v < best - 1e-5:
            best, bad = v, 0
            state = {kk: w.detach().cpu().clone() for kk, w in net.state_dict().items()}   # 최고 모델은 CPU 메모리에
        else:
            bad += 1
            if bad >= a.patience:
                print(f"  검증 오차가 {a.patience}번 연속 안 줄어 멈춤 (조기 종료)")
                break
    net.load_state_dict(state)

    rows = (t["date"] > tm.TRAIN_END).to_numpy()
    pred = np.zeros_like(Y)
    net.eval()
    with torch.no_grad():
        for b in loop(rows, False):
            pred[b] = net(*batch(b)).cpu().numpy() / 10.0
    free_gpu(torch, dev, net, opt)                                   # 예측 끝 → GPU 즉시 반납 (학과 서버 규칙)
    rr = np.flatnonzero(rows)
    res = pd.DataFrame({"series_id": np.repeat(t.loc[rr, "series_id"].to_numpy(), len(H)),
                        "date": np.repeat(t.loc[rr, "date"].dt.strftime("%Y-%m-%d").to_numpy(), len(H)),
                        "h": np.tile(H, len(rr)), "model": name, "pred": pred[rr].reshape(-1).round(6)})
    f = out / f"deep_{a.arch}.csv"
    res.to_csv(f, index=False, encoding="utf-8-sig")
    torch.save(state, out / f"deep_{a.arch}.pt")
    print(f"\n저장: {f} ({len(res):,}행) · 모델 {out / f'deep_{a.arch}.pt'} · 총 {time.time() - t0:.0f}초")
    print("다음:  python compare_models.py --deep results_compare/deep_lstm.csv results_compare/deep_transformer.csv")


if __name__ == "__main__":
    main()
