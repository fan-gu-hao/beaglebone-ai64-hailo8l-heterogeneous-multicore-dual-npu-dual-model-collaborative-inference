SUPPORT = r'''from pathlib import Path
from contextlib import nullcontext
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request

ROOT = Path('/home/debian/interaction_demo')
LOG_DIR = ROOT / 'service-logs'
CAMERA = Path('/dev/v4l/by-id/usb-046d_C270_HD_WEBCAM_200901010001-video-index0')
MAX_LOG_BYTES = 8 * 1024 * 1024
ZERO_PENDING = False

def request_zero(signum, frame):
    global ZERO_PENDING
    ZERO_PENDING = True

def take_zero():
    global ZERO_PENDING
    value, ZERO_PENDING = ZERO_PENDING, False
    return value

def sensor_signals():
    signal.signal(signal.SIGUSR1, request_zero)

class RollingText:
    def __init__(self, name):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.path = LOG_DIR / (name + '.jsonl')
        self.lock = threading.RLock()
        self.stream = self.path.open('ab')

    def write(self, text):
        raw = text.encode('utf-8')
        if len(raw) > MAX_LOG_BYTES:
            raise RuntimeError('單筆紀錄超過檔案大小上限。')
        with self.lock:
            if self.stream.tell() + len(raw) > MAX_LOG_BYTES:
                self.stream.close()
                for index in range(3, 0, -1):
                    old = Path(str(self.path) + '.' + str(index-1)) if index > 1 else self.path
                    if old.exists():
                        old.replace(Path(str(self.path) + '.' + str(index)))
                self.stream = self.path.open('ab')
            self.stream.write(raw)
            self.stream.flush()
        return len(text)

    def close(self):
        with self.lock:
            self.stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

def open_log(name):
    return RollingText(name)

def worker_stderr():
    return nullcontext(sys.stderr)

def read(path):
    return path.read_text().strip('\x00 \t\r\n')

def core(name):
    found = [p for p in Path('/sys/class/remoteproc').glob('remoteproc*')
             if read(p / 'name') == name]
    if len(found) != 1:
        raise RuntimeError('找不到唯一符合名稱的遠端核心：' + name)
    return found[0]

def wait(check, timeout):
    end = time.monotonic() + timeout
    last = '就緒條件不符'
    while time.monotonic() < end:
        try:
            if check():
                return
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            last = str(exc)
        time.sleep(.25)
    raise RuntimeError('啟動等候逾時：' + last)

def devices(role):
    if role == 'sensors':
        subprocess.run(['modprobe', 'i2c-dev'], check=True, timeout=15)
        from interaction_sensor_io import mlx_bus
        def check():
            core('5c00000.r5f')
            return bool(list(Path('/dev').glob('gpiochip*'))) and Path(f'/dev/i2c-{mlx_bus()}').exists()
    else:
        def check():
            core('64800000.dsp')
            return CAMERA.exists() and Path('/dev/hailo0').exists()
    wait(check, 60)
    print('裝置已就緒：' + role, flush=True)

def sensor_ready():
    value = json.loads((ROOT / 'status.json').read_text())
    return (value.get('boot_id') == read(Path('/proc/sys/kernel/random/boot_id'))
            and value.get('phase') == 'running'
            and value.get('presence', {}).get('valid') is True
            and 0 <= time.monotonic_ns() - value.get('host_monotonic_ns', 0) <= 2_000_000_000)

def rezero(pid):
    if pid <= 1:
        raise RuntimeError('感測服務程序編號無效。')
    requested = time.monotonic_ns()
    os.kill(pid, signal.SIGUSR1)
    started = False
    def finished():
        nonlocal started
        value = json.loads((ROOT / 'status.json').read_text())
        if value.get('phase') == 'zeroing' and value.get('host_monotonic_ns', 0) >= requested:
            started = True
        return started and sensor_ready()
    wait(finished, 90)
    print('秤台已重新歸零，R5F 持續運行。', flush=True)

def status():
    good = True
    for unit in ('bbai64-interaction-sensors.service', 'bbai64-interaction-vision.service'):
        result = subprocess.run(['systemctl', 'is-active', unit], capture_output=True, text=True, timeout=10)
        print(unit, '：', result.stdout.strip())
        good = good and result.returncode == 0
    for name in ('5c00000.r5f', '64800000.dsp'):
        target = core(name)
        state = read(target / 'state')
        print(name, '：', state)
        good = good and state == 'running'
    previous = None
    for _ in range(2):
        with urllib.request.urlopen('http://127.0.0.1:8080/state', timeout=5) as response:
            value = json.load(response)
        vision, sensors = value['vision'], value['sensors']
        good = good and bool(vision.get('valid') and sensors.get('usable'))
        if previous is not None:
            good = good and vision.get('frame') != previous
        previous = vision.get('frame')
        time.sleep(.5)
    print('秤台：', sensors.get('presence'))
    print('溫度：', sensors.get('temperature'))
    print('影像：', round(vision.get('fps', 0), 1), '張／秒')
    pose = vision.get('pose', {})
    print('姿態：', str(pose.get('visible')) + '/17' if pose.get('valid') else pose.get('message'))
    good = good and bool(sensors.get('temperature', {}).get('valid')) and not pose.get('error')
    print('網頁：http://192.168.1.253:8080')
    if not good:
        raise RuntimeError('仍有服務或資料未就緒，請保留以上輸出。')
    print('PASS：服務、兩顆遠端核心、感測資料與更新中的影像均正常。')

if __name__ == '__main__':
    try:
        if sys.argv[1] == 'devices':
            devices(sys.argv[2])
        elif sys.argv[1] == 'ready':
            wait(sensor_ready, 120)
            print('空秤基準已建立，感測資料可用。', flush=True)
        elif sys.argv[1] == 'status':
            status()
        elif sys.argv[1] == 'zero':
            rezero(int(sys.argv[2]))
        else:
            raise RuntimeError('未知的服務指令。')
    except Exception as exc:
        raise SystemExit('停止：' + str(exc))
'''

from pathlib import Path
import ast
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import tempfile

HOME_DIR = Path('/home/debian')
APP = HOME_DIR / 'interaction_demo'
UNIT_NAMES = (
    'bbai64-interaction-sensors.service',
    'bbai64-interaction-vision.service',
    'bbai64-interaction.target'
)
EXPECTED_SOURCES = {
    'interaction_sensors.py':
        '407386bba6c342cd5eff6e6588cdcb2d8b0552fbcf9aba209d595e9119741b96',
    'interaction_sensor_io.py':
        '3c91785c3a4c48c5e000fabdb34449a508f2070de7acbeb65a0b6aaa06d206f4',
}

# Keep the captured installer inputs and their SHA256 checks intact.
# The browser does not display frame rate; /state still supplies it to diagnostics.
_RATE_UPDATES = (
    ("put('speed',v.valid?v.fps.toFixed(1)+' 張／秒':'暫無有效影像');", ""),
    ("put('speed','暫無有效影像');", ""),
)
_CARDS_END = '</div>\n<p id="notice">'
_POSE_CARD = '<div class="card">C71 人體姿態<strong id="pose">等待人物</strong></div>'

# Baked into the vision entry point, so both a fresh install and an existing
# board use the same presentation without an additional runtime dependency.
DASHBOARD_VIEW = r'''def dashboard_view(encoded):
    html = encoded.decode("utf-8")

    def once(before, after):
        nonlocal html
        if html.count(before) != 1:
            raise ValueError("展示網頁版本不同，找不到唯一的版面位置：" + before[:40])
        html = html.replace(before, after, 1)

    # Older boards may still have the rate card. Keep /state and service logs intact.
    if 'id="speed"' in html:
        once('<div class="card">影像處理速度<strong id="speed">等待資料</strong></div>', '')
        once("put('speed',v.valid?v.fps.toFixed(1)+' 張／秒':'暫無有效影像');", '')
        once("put('speed','暫無有效影像');", '')
    once("'傳圖 '+p.upload_ms.toFixed(1)+' 毫秒｜推論請求往返 '+p.run_rpc_ms.toFixed(1)+\n  ' 毫秒｜", "'")
    css = """
*{box-sizing:border-box}
body{--edge:clamp(12px,1.35vw,24px);margin:0;max-width:none;padding:var(--edge);
  font:16px/1.35 system-ui,"Microsoft JhengHei",sans-serif}
#desk-view{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.12fr);
  grid-template-rows:auto auto 1fr;grid-template-areas:"overview camera" "results camera" "history camera";
  align-items:start;gap:8px clamp(16px,1.6vw,30px);min-height:calc(100vh - 2 * var(--edge))}
#desk-view>section{min-width:0;overflow-wrap:anywhere}
.overview{grid-area:overview}.camera{grid-area:camera;--image-room:calc(100vh - 5.5rem)}
.results{grid-area:results}.history{grid-area:history}
h1{margin:0 0 3px;font-size:clamp(23px,2vw,32px);line-height:1.18}
h2{margin:0 0 6px;font-size:clamp(17px,1.4vw,22px);line-height:1.25}
small{display:block;font-size:.84em;line-height:1.35}
.cards{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:10px 0 6px}
.card{padding:8px 12px}.card strong{margin-top:3px;font-size:clamp(18px,1.5vw,24px)}
#pose-detail,#notice,#tip,#objects{margin:4px 0}
#hand,#fusion{margin:5px 0;padding:6px 10px;max-width:none}
button{margin:3px 5px 2px 0;padding:5px 10px;font-size:.94em}
#tip,.results,#events{font-size:.92em}
.camera .stage{width:min(100%,calc(var(--image-room) * var(--frame-ratio,1.333333)));
  max-width:none;margin:0 auto}
.stage img{width:100%;height:auto}.stage canvas{touch-action:manipulation}
#events{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 16px;margin:0;padding:0}
#events li{margin:0 0 0 1.9em;line-height:1.32}
@media(min-width:850px) and (max-height:775px){
  body{font-size:15px}.cards{margin:6px 0 4px}.card{padding:6px 10px}
  #desk-view:has(#events li:nth-child(7)){grid-template-areas:"overview camera" "results camera" "history history";
    grid-template-rows:auto minmax(0,1fr) auto}
  #desk-view:has(#events li:nth-child(7)) .camera{--image-room:calc(100vh - 13.5rem)}
  #desk-view:has(#events li:nth-child(7)) #events{grid-template-columns:repeat(3,minmax(0,1fr))}
}
@media(max-width:849px){
  #desk-view{grid-template-columns:minmax(0,1fr);grid-template-rows:auto;
    grid-template-areas:"overview" "camera" "results" "history";min-height:0}
  .camera{--image-room:70vh}#events{grid-template-columns:1fr}
}
@media(max-width:480px){.cards{gap:4px}.card{padding:6px;font-size:.85em}}
"""
    once('</style><h1>', css + '</style><main id="desk-view"><section class="overview" aria-label="感測狀態與秤台設定"><h1>')
    stage = '<div class="stage"><img id="video" alt="即時影像"><canvas id="roi"></canvas></div>'
    once(stage, '</section><section class="camera" aria-labelledby="camera-title"><h2 id="camera-title">即時影像</h2>' +
         stage + '</section><section class="results" aria-label="辨識結果與圖例">')
    once('<h2>最近事件</h2>', '</section><section class="history" aria-labelledby="events-title"><h2 id="events-title">最近事件</h2>')
    once('</ol>\n<script>', '</ol></section></main>\n<script>')
    once('<p id="hand" style="padding:14px;background:#223147;color:#e9b8ff">',
         '<p id="hand" style="background:#223147;color:#e9b8ff">')
    # Never letterbox/crop the camera under a canvas of a different size.
    once('video.onload=draw;', """let frameRatio=0;
video.onload=()=>{const ratio=video.naturalWidth/video.naturalHeight;
if(ratio>0&&ratio!==frameRatio){frameRatio=ratio;video.parentElement.style.setProperty('--frame-ratio',String(ratio));}draw();};""")
    return html.encode("utf-8")
'''


def with_dashboard(source):
    """Install only the final page transformation, retaining all board-specific edits."""
    if DASHBOARD_VIEW in source and 'app.fusion_ui.PAGE = dashboard_view(' in source:
        return source
    tree = ast.parse(source)
    entry, = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'install']
    page, = [n for n in entry.body if isinstance(n, ast.FunctionDef) and n.name == 'page']
    assign, = [n for n in page.body if isinstance(n, ast.Assign) and
               any(ast.unparse(t) == 'app.fusion_ui.PAGE' for t in n.targets)]
    val = assign.value
    if (assign.lineno != assign.end_lineno or not isinstance(val, ast.Call)
            or not isinstance(val.func, ast.Attribute) or val.func.attr != 'encode'
            or any(getattr(n, 'name', '') == 'dashboard_view' for n in tree.body)):
        raise ValueError('影像服務的網頁入口不同，未修改。')
    lines = source.splitlines(keepends=True)
    lines[assign.lineno - 1] = (' ' * assign.col_offset + 'app.fusion_ui.PAGE = dashboard_view(' +
                                ast.get_source_segment(source, val) + ')\n')
    lines.insert(entry.lineno - 1, DASHBOARD_VIEW + '\n')
    result = ''.join(lines)
    compile(result, 'interaction_actions.py', 'exec')
    return result

SERVICE_LABELS = {
    "c71_pose_client.py": (
        ("推論完成回覆不符。", "推論回覆的格式、影格編號或輸出長度不符。"),
    ),
    "interaction_actions.py": (
        ("尚未確認手腕接近", "此影格無足夠的手腕接近證據"),
    ),
    "interaction_app.py": (
        ("影像正常；感測器尚未就緒或資料逾時", "影像正常；感測資料無效或逾時"),
        ('<div class="card">影像處理速度<br><strong id="speed">等待資料</strong></div>', ""),
        *_RATE_UPDATES,
    ),
    "interaction_fusion.py": (
        ("再點選對角，完成區域設定。", "再點選對角以設定秤台範圍。"),
        ('<div class="card">影像處理速度<strong id="speed">等待資料</strong></div>', ""),
        *_RATE_UPDATES,
    ),
    "interaction_pose_app.py": (
        ('<strong id="speed">等待資料</strong></div></div>', _CARDS_END),
        ('<strong id="speed">等待資料</strong></div>' + _POSE_CARD + '</div><p id="pose-detail"></p>',
         _POSE_CARD + '</div><p id="pose-detail"></p>\n<p id="notice">'),
    ),
    "interaction_sensor_io.py": (
        ("尚未取得溫度", "等待第一筆溫度讀值"),
    ),
    "interaction_sensors.py": (
        ("R5F 清理未完成：", "R5F 停止或韌體還原失敗："),
        ("，請貼回狀態。", "，無法啟動感測韌體。"),
    ),
}

def need(condition, message):
    if not condition:
        raise RuntimeError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def expression(code):
    return ast.parse(code, mode='eval').body

class ServiceVersion(ast.NodeTransformer):
    def __init__(self, name):
        self.name, self.counts = name, {}

    def changed(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1

    def visit_FunctionDef(self, node):
        if self.name == 'interaction_sensors.py' and node.name == 'obtain_zero':
            loop = node.body[0]
            need(
                isinstance(loop, ast.While)
                and 'input(' in ast.unparse(loop.body[0])
                and ast.unparse(loop.body[1].test) == "answer == 'q'",
                '歸零函式結構不同。'
            )
            loop.body[:2] = ast.parse(
                "print('自動建立空秤基準，請保持秤台清空、手離開。', flush=True)"
            ).body
            self.changed('zero')
        node = self.generic_visit(node)
        if self.name == 'interaction_sensors.py' and node.name == 'main':
            node.body.insert(0, ast.Expr(expression('sensor_signals()')))
            self.changed('signals')
        return node

    def visit_If(self, node):
        if self.name == 'interaction_sensors.py' and 'sys.stdin' in ast.unparse(node.test):
            commands = [
                n for n in node.body
                if isinstance(n, ast.If)
                and ast.unparse(n.test) == "command == 'z'"
            ]
            need(len(commands) == 1, '重新歸零指令結構不同。')
            self.changed('keyboard')
            return ast.If(expression('take_zero()'), commands[0].body, [])
        return self.generic_visit(node)

    def visit_Assign(self, node):
        target = ast.unparse(node.targets[0])
        if self.name in ('interaction_app.py', 'interaction_pose_app.py') and target == 'ROOT':
            node.value = expression("Path('/home/debian/interaction_demo')")
            self.changed('root')
        if self.name in ('interaction_sensor_io.py', 'interaction_fusion.py') and target == 'self.log':
            key = 'sensors' if self.name == 'interaction_sensor_io.py' else 'events'
            node.value = expression(f'open_log({key!r})')
            self.changed('log')
        if self.name == 'interaction_fusion.py' and target == 'self.log_path':
            node.value = expression("LOG_DIR / 'events.jsonl'")
            self.changed('logpath')
        return self.generic_visit(node)

    def visit_Call(self, node):
        if self.name == 'interaction_app.py' and ast.unparse(node.func) == 'cv2.VideoCapture':
            need(
                len(node.args) == 2 and ast.unparse(node.args[0]) == '0',
                '攝影機開啟方式不同。'
            )
            node.args[0] = expression('str(CAMERA)')
            self.changed('camera')
        return self.generic_visit(node)

    def visit_With(self, node):
        if self.name == 'interaction_pose_app.py':
            for item in node.items:
                target = ast.unparse(item.optional_vars) if item.optional_vars else ''
                if target in ('errors', 'records'):
                    item.context_expr = expression(
                        'worker_stderr()' if target == 'errors'
                        else "open_log('vision-pose')"
                    )
                    self.changed(target)
        return self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            for old, new in SERVICE_LABELS.get(self.name, ()):
                node.value = node.value.replace(old, new)
            if self.name == 'interaction_sensors.py':
                node.value = node.value.replace(
                    '空秤取樣約 7 秒', '正在暖機及取樣建立零點'
                )
                node.value = node.value.replace(
                    '輸入 z 重新歸零', '使用服務指令重新歸零'
                )
                if '輸入 z 再按 Enter' in node.value:
                    node.value = '感測服務已開始；使用服務指令可重新歸零。'
            if '按 Ctrl+C 結束此視窗' in node.value:
                node.value = '開機展示服務已啟動。'
        return node

def convert(name, source):
    expected = {
        'interaction_sensors.py': {'zero':1, 'signals':1, 'keyboard':1},
        'interaction_sensor_io.py': {'log':1},
        'interaction_fusion.py': {'log':1, 'logpath':1},
        'interaction_app.py': {'root':1, 'camera':1},
        'interaction_pose_app.py': {'root':1, 'errors':1, 'records':1},
    }
    transform = ServiceVersion(name)
    tree = transform.visit(ast.parse(source))
    need(
        transform.counts == expected.get(name, {}),
        f'{name} 程式結構不符：{transform.counts}'
    )
    tree.body.insert(0, ast.parse(
        'from service_support import open_log, LOG_DIR, CAMERA, '
        'worker_stderr, sensor_signals, take_zero'
    ).body[0])
    result = ast.unparse(ast.fix_missing_locations(tree)) + '\n'
    if name == 'interaction_actions.py':
        result = with_dashboard(result)
    compile(result, name, 'exec')
    if name == 'interaction_sensors.py':
        need(
            'sys.stdin' not in result and 'input(' not in result,
            '仍有鍵盤輸入等待。'
        )
    return result

def units(work):
    common = f'''RequiresMountsFor=/home/debian/interaction_demo
PartOf=bbai64-interaction.target

[Service]
Type=exec
User=root
WorkingDirectory={work}
Environment=PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
Environment=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
StandardInput=null
StandardOutput=journal
StandardError=journal
KillSignal=SIGINT
KillMode=mixed
TimeoutStopSec=30
SuccessExitStatus=130
'''
    sensor = (
        '# BBAI64 interaction autostart v1\n'
        '[Unit]\n'
        'Description=BBAI64 R5F presence and temperature\n'
        + common + f'''ExecStartPre=/usr/bin/python3 {work}/service_support.py devices sensors
ExecStart=/usr/bin/python3 -u {work}/interaction_sensors.py /home/debian/hx711-mcu2_0.elf
ExecStartPost=/usr/bin/python3 {work}/service_support.py ready
ExecReload=/usr/bin/python3 {work}/service_support.py zero $MAINPID
TimeoutStartSec=210
Restart=no
'''
    )
    video = (
        '# BBAI64 interaction autostart v1\n'
        '[Unit]\n'
        'Description=BBAI64 Hailo and C71 interaction web\n'
        'After=network.target bbai64-interaction-sensors.service\n'
        'Wants=bbai64-interaction-sensors.service\n'
        'StartLimitIntervalSec=180\n'
        'StartLimitBurst=3\n'
        + common + f'''ExecStartPre=/usr/bin/python3 {work}/service_support.py devices vision
ExecStart=/usr/bin/python3 -u {work}/interaction_actions.py
TimeoutStartSec=90
Restart=on-failure
RestartSec=5
'''
    )
    target = '''# BBAI64 interaction autostart v1
[Unit]
Description=BBAI64 interaction sensing and vision services
Wants=bbai64-interaction-sensors.service bbai64-interaction-vision.service
After=bbai64-interaction-sensors.service bbai64-interaction-vision.service

[Install]
WantedBy=multi-user.target
'''
    return dict(zip(UNIT_NAMES, (sensor, video, target)))

def main():
    need(os.geteuid() == 0, '請在板子使用 sudo 執行。')
    need(
        'BeagleBone AI-64' in Path('/proc/device-tree/model').read_text(),
        '板子型號不符。'
    )
    guard = (APP / '.autostart-install.lock').open('a')
    fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)

    pointer = APP / 'service-current'
    need(
        not pointer.exists() or pointer.is_symlink(),
        'service-current 已被一般目錄使用。'
    )
    if pointer.is_symlink():
        need(
            pointer.resolve().parent == APP
            and pointer.resolve().name.startswith('service-v1.'),
            '既有服務連結用途不同。'
        )

    names = (
        'interaction_app.py', 'interaction_fusion.py',
        'interaction_pose_app.py', 'interaction_pose_stable.py',
        'interaction_actions.py', 'c71_pose_client.py'
    )
    originals = {name: (APP / name).read_bytes() for name in names}
    for name, expected in EXPECTED_SOURCES.items():
        originals[name] = (HOME_DIR / name).read_bytes()
        need(sha(originals[name]) == expected, '感測程式已變更：' + name)

    firmware_checks = {
        HOME_DIR / 'hx711-mcu2_0.elf':
            '764a9ca96bd0b31790aa30d05d4e817b7619d8a6f6573eaf9db4adab361380f5',
        HOME_DIR / 'c71-pose-v2.xe71':
            '090670a08ad59b341da7219cd6e47c7a6d26e5fe4eae0a110782f28b4ed80399',
        APP / 'models/yolov8n_custom_hailo8l-317500776eaf.hef':
            '317500776eaf552016a08e6171e050a24f6c48c0d22fbe585c17b467a8999674',
    }
    for path, expected in firmware_checks.items():
        need(
            sha(path.read_bytes()) == expected,
            '模型或韌體版本不同：' + str(path)
        )

    need((HOME_DIR / 'c71_pose_selftest.py').is_file(), '缺少 C71 支援程式。')
    need((HOME_DIR / 'c71-pose-v2-build.json').is_file(), '缺少 C71 建置紀錄。')
    need(os.access(APP / 'hailo_worker', os.X_OK), 'Hailo 執行程式缺少或不能執行。')

    unit_root = Path('/etc/systemd/system')
    previous = {}
    for name in UNIT_NAMES:
        probe = subprocess.run(
            ['systemctl', 'is-active', name],
            capture_output=True, text=True
        )
        need(
            probe.stdout.strip() not in
            ('active', 'activating', 'deactivating', 'reloading'),
            '服務正在使用，安裝已停止：' + name
        )
        path = unit_root / name
        need(not path.is_symlink(), '服務路徑是既有連結：' + name)
        previous[name] = path.read_bytes() if path.exists() else None
        need(
            previous[name] is None
            or previous[name].startswith(b'# BBAI64 interaction autostart v1\n'),
            '同名服務已有其他用途：' + name
        )

    prepared = {
        name: convert(name, raw.decode())
        for name, raw in originals.items()
    }
    compile(SUPPORT, 'service_support.py', 'exec')

    work = Path(tempfile.mkdtemp(prefix='service-v1.', dir=APP))
    work.chmod(0o755)
    for folder in ('original', 'units', 'previous-units'):
        (work / folder).mkdir()

    for name, raw in originals.items():
        (work / 'original' / name).write_bytes(raw)
        (work / name).write_text(prepared[name], encoding='utf-8')
    (work / 'service_support.py').write_text(SUPPORT, encoding='utf-8')

    config = units(work)
    for name, source in config.items():
        (work / 'units' / name).write_text(source)
        if previous[name] is not None:
            (work / 'previous-units' / name).write_bytes(previous[name])

    subprocess.run(
        ['systemd-analyze', 'verify']
        + [str(work / 'units' / name) for name in UNIT_NAMES],
        check=True
    )

    manifest = dict(
        directory=str(work),
        originals={k:sha(v) for k,v in originals.items()},
        generated={
            p.name:sha(p.read_bytes())
            for p in work.glob('*.py')
        },
        units=list(UNIT_NAMES)
    )
    (work / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n'
    )

    was_enabled = subprocess.run(
        ['systemctl', 'is-enabled', UNIT_NAMES[2]],
        capture_output=True
    ).returncode == 0

    try:
        for name in UNIT_NAMES:
            path = unit_root / name
            temporary = path.with_name(name + '.installing')
            temporary.write_text(config[name])
            temporary.chmod(0o644)
            temporary.replace(path)
        subprocess.run(['systemctl', 'daemon-reload'], check=True)
        subprocess.run(['systemctl', 'enable', UNIT_NAMES[2]], check=True)
    except BaseException:
        if not was_enabled:
            subprocess.run(
                ['systemctl', 'disable', UNIT_NAMES[2]],
                capture_output=True
            )
        for name, raw in previous.items():
            path = unit_root / name
            if raw is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(raw)
        subprocess.run(['systemctl', 'daemon-reload'], check=False)
        raise

    temporary = APP / '.service-current.installing'
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(work.name)
    temporary.replace(pointer)

    print('\nPASS：服務版與開機設定已安裝，下次開機生效。')
    print('服務版：', work)
    print('原始程式保留；目前兩個執行中的程式未停止。')
    print('請清空秤台，再執行 sudo reboot。')

def update_running_dashboard():
    """Update just the active vision service; do not reconfigure sensors or boot."""
    import time
    import urllib.request

    unit = UNIT_NAMES[1]
    need(os.geteuid() == 0, '請以 sudo 執行。')
    raw_dir = subprocess.check_output(
        ['systemctl', 'show', unit, '-p', 'WorkingDirectory', '--value'], text=True).strip()
    work = Path(raw_dir).resolve(strict=True)
    need(work.parent == APP and work.name.startswith('service-v1.'), '影像服務目錄不同。')
    entry = work / 'interaction_actions.py'
    need(entry.is_file() and not entry.is_symlink(), '影像服務程式不存在或是符號連結。')
    lock = (APP / '.autostart-install.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def served():
        with urllib.request.urlopen('http://127.0.0.1:8080/', timeout=3) as response:
            return response.read()

    def install_bytes(data):
        fd, tmp = tempfile.mkstemp(dir=work, prefix='.dashboard-')
        try:
            mode = entry.stat()
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
                os.fchown(f.fileno(), mode.st_uid, mode.st_gid)
                os.fchmod(f.fileno(), mode.st_mode & 0o777)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, entry)
        finally:
            Path(tmp).unlink(missing_ok=True)

    live = served()
    raw = entry.read_bytes()
    revised = with_dashboard(raw.decode('utf-8')).encode('utf-8')
    if revised == raw and b'id="desk-view"' in live:
        print('展示網頁已是左右分欄版本。')
        return
    need(revised != raw and b'id="desk-view"' not in live, '執行中與磁碟上的網頁版本不同。')
    ns = {}
    exec(DASHBOARD_VIEW, ns)
    expected = ns['dashboard_view'](live)
    directory = Path(tempfile.mkdtemp(prefix='bbai64-dashboard-', dir='/var/backups'))
    shutil.copy2(entry, directory / entry.name)
    print('原程式備份：', directory / entry.name, flush=True)
    install_bytes(revised)
    try:
        subprocess.run(['systemctl', 'restart', unit], check=True)
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            try:
                if served() == expected:
                    print('右側即時影像與新版網頁已生效。')
                    return
            except OSError:
                pass
            time.sleep(1)
        raise RuntimeError('未能由板子的網頁驗證新版內容')
    except BaseException:
        install_bytes(raw)
        subprocess.run(['systemctl', 'restart', unit], check=False)
        print('已恢復原影像服務程式。', flush=True)
        raise

if __name__ == '__main__':
    import sys
    try:
        if sys.argv[1:] == ['--dashboard-only']:
            update_running_dashboard()
        elif not sys.argv[1:]:
            main()
        else:
            raise SystemExit('參數不符。既有板子的網頁更新請使用 --dashboard-only。')
    except Exception as exc:
        raise SystemExit('安裝停止：' + str(exc))
