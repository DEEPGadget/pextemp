# pextemp

Broadcom PEX89000(Atlas) 계열 PCIe Gen5 스위치 칩의 온도를 리눅스 호스트에서 실시간으로 읽는 도구입니다. 스위치 보드 제조사 도구나 BMC 없이, OS에서 바로 읽은 값을 섀시 팬 제어에 쓰려고 만들었습니다.

모든 동작은 **읽기 전용**입니다. 스위치 설정이나 펌웨어는 건드리지 않습니다.

## 원리

PEX89000 스위치는 칩마다 **관리 엔드포인트**(PCI ID `1000:00b2`, "PCIe Switch management endpoint")를 하나씩 내놓습니다. 리눅스 기본 드라이버 `mpt3sas`가 이 장치를 가상 SAS 컨트롤러로 잡고, 그 뒤에 SCSI 인클로저(SES) 장치 하나가 생깁니다(`BROADCOM RDK`, `/dev/sgN`).

이 SES 장치의 Enclosure Status 페이지(0x02)에 스위치의 센서 값이 들어 있습니다.

| 항목 | 개수 | 비고 |
|---|---|---|
| 온도 센서 (`TempSense01`–`05`) | 5 | °C 단위. 임계값 페이지(0x05) 기준 경고 105 °C, 위험 115 °C |
| 전압 센서 (`VoltageSense01`–`03`) | 3 | 약 0.79 V, 0.79 V, 1.82 V |
| 냉각 요소 | 1 | 스위치가 직접 돌리는 팬은 없음(항상 0 rpm, Off) |

센서마다 이름이 없어서 칩의 어느 위치인지는 알 수 없습니다. 측정해 보면 s4가 거의 항상 가장 높고 s1이 항상 가장 낮으며, 차이는 2–5 °C입니다. 그래서 이 도구는 **스위치마다 5개 센서 중 최고값**을 대표값으로 씁니다.

참고로 LSI/Broadcom 컨트롤러에서 흔히 쓰는 MPI 설정 페이지 IO Unit Page 7/8(IOC 온도)은 이 스위치 펌웨어에 없습니다(IOCStatus 0x22). `tools/mpicfg.c`는 이를 확인할 때 쓴 읽기 전용 스캐너입니다.

## 요구 사항

- 스위치가 관리 엔드포인트를 노출하도록 설정돼 있을 것. 보드 설정이나 펌웨어에 따라 꺼져 있으면 읽을 방법이 없습니다.
- `mpt3sas` 드라이버가 `1000:00b2`에 붙어 있을 것(Ubuntu 24.04 기본 커널에서 확인).
- `sg3-utils` 패키지(`sg_ses`), root 권한.
- Python 3(`pex_watch.py`), bash(`pex_temp.sh`).

먼저 아래 두 명령으로 확인합니다.

```sh
lspci -nn -k -d 1000:00b2      # 스위치 수만큼 보이고 "Kernel driver in use: mpt3sas"인지
lsscsi -g | grep RDK           # BROADCOM RDK 인클로저가 스위치 수만큼 있는지
sudo apt install sg3-utils lsscsi
```

## 사용법

### 실시간 모니터 `pex_watch.py`

```sh
sudo ./pex_watch.py                  # 1초마다 갱신, Ctrl-C로 종료
sudo ./pex_watch.py -i 2             # 2초마다
sudo ./pex_watch.py --log temps.csv  # 화면 표시와 함께 모든 값을 CSV로 저장
sudo ./pex_watch.py --once           # 한 번만 출력
```

```
PCIe switch temperature (C)  2026-11-30 07:02:59  every 1s  running 0s  warn 105 / crit 115

sw  bus  numa   s1  s2  s3  s4  s5   max  start    Δ  peak   volts
A   53   0      40  43  41  43  41    43     43   +0    43   0.79 0.79 1.82
C   6a   0      63  65  66  67  65    67     67   +0    67   0.80 0.81 1.82
D   83   1      51  54  54  55  53    55     55   +0    55   0.79 0.78 1.82
B   9b   1      60  63  63  63  62    63     63   +0    63   0.80 0.80 1.82

hottest: switch C 67 C
```

| 열 | 뜻 |
|---|---|
| `sw` | 스위치 이름. 기본은 상위 포트 버스 번호, `PEX_NAMES`로 지정 가능 |
| `bus` | 스위치 상위 포트(upstream port)의 PCI 버스 번호 |
| `numa` | 스위치가 붙은 CPU 소켓(NUMA 노드) |
| `s1`–`s5` | 온도 센서 5개 (°C) |
| `max` | 5개 중 최고값 |
| `start`, `Δ`, `peak` | 시작 시 최고값, 시작 대비 변화, 실행 중 최고값 |
| `volts` | 전압 센서 3개 |

80 °C 이상은 노란색, 105 °C(경고) 이상은 빨간색, 115 °C(위험) 이상은 굵은 빨간색으로 표시합니다. 스위치 4개를 한 번 읽는 데 약 0.05초 걸립니다.

CSV 열: `epoch,time,switch,upstream,t1,t2,t3,t4,t5,max,v1,v2,v3`

### 스크립트용 `pex_temp.sh`

```sh
sudo ./pex_temp.sh             # 표 한 번
sudo ./pex_temp.sh --max       # 모든 스위치 중 가장 높은 온도, 정수 하나 (팬 제어 입력용)
sudo ./pex_temp.sh --csv       # 스위치마다 한 줄: epoch,switch,upstream,t1..t5,max
sudo ./pex_temp.sh --watch 5   # 5초마다 표
```

### 스위치 이름 붙이기

PCI 주소로 장치를 찾지 않으므로 서버마다 주소가 달라도 그대로 동작합니다. SES 장치를 제조사와 모델(`BROADCOM` / `RDK`)로 찾고, sysfs의 PCI 경로를 따라 올라가 첫 번째 Broadcom 브리지를 그 스위치의 상위 포트로 잡습니다.

보드 위 위치로 이름을 붙이려면 상위 포트 버스 번호와 이름을 짝지어 줍니다.

```sh
sudo PEX_NAMES="53=A,6a=C,83=D,9b=B" ./pex_watch.py
```

## 팬 제어에 쓸 때

- 대표값은 `pex_temp.sh --max`(모든 스위치, 모든 센서 중 최고값)를 권장합니다. 보드 가운데처럼 바람을 덜 받는 스위치가 자연히 기준이 됩니다.
- 스위치 온도는 천천히 움직입니다. 아래 시험에서 부하를 3분 걸었을 때 1–3 °C만 올랐고, 부하를 멈춘 뒤 2분이 지나도 1–2 °C 높은 상태였습니다. 팬 곡선은 짧은 변동보다 추세를 따라가도록 잡는 편이 낫습니다.
- 경고 105 °C / 위험 115 °C는 스위치 펌웨어가 SES로 알려 주는 값입니다. Broadcom 칩 사양의 한계와 같은지는 확인하지 않았으므로, 팬 제어 목표는 이보다 충분히 낮게 잡으세요.

## 검증 환경과 측정 예

- 스위치 보드: Supermicro AOM-G5-620-4H (PEX89104 × 4, synthetic 모드), 스위치 펌웨어 04.18.00.00
- 호스트: ASRock Rack TURIN2D24G-2L+ (AMD EPYC 9355 × 2), Ubuntu 24.04.4, 커널 6.8.0-124, mpt3sas 43.100.00.00
- 스위치마다 PCIe 가속 카드(FuriosaAI RNGD) 3–4장

섀시 팬 최대 상태에서 카드 14장으로 LLM 서빙 부하를 약 3분 걸었을 때, 스위치별 최고 센서 값(°C):

| 스위치 | 대기 | 부하 중 최고 | 부하 후 2분 |
|---|---|---|---|
| A (가장자리) | 42–43 | 44 | 43 |
| C (중앙) | 66–67 | 69 | 68 |
| D (가장자리) | 54–55 | 57 | 56 |
| B (중앙) | 62–63 | 65 | 64 |

스위치 온도는 자체 트래픽보다 보드 위 위치(바람을 얼마나 받는지)에 더 크게 좌우됐습니다. 가운데 있는 B·C는 주변 카드에 가려 바람을 덜 받습니다. A는 이 시험에서 카드 2장만 일했습니다. 다른 서버에서는 아직 시험하지 않았습니다.

## 파일

| 파일 | 내용 |
|---|---|
| `pex_watch.py` | 실시간 모니터 (센서 전체, 최고값, 변화, 전압, CSV 기록) |
| `pex_temp.sh` | 한 번 읽기 / 최고값 / CSV / 주기 출력 (팬 제어 스크립트 연동용) |
| `tools/mpicfg.c` | `/dev/mpt3ctl`로 MPI 설정 페이지를 읽는 진단 도구. PAGE_HEADER, READ_CURRENT만 보냅니다. `gcc -O2 -o mpicfg tools/mpicfg.c` 후 `sudo ./mpicfg scan 0`, `sudo ./mpicfg read 0 0x0f 0 0x14` |
