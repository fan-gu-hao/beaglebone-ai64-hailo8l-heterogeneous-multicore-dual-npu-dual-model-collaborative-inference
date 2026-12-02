from service_support import open_log, LOG_DIR, CAMERA, worker_stderr, sensor_signals, take_zero
from collections import deque
import json
import math
import sys
import threading
import time
import types
import cv2
sys.dont_write_bytecode = True
import interaction_pose_stable as stable
app = stable.app

class HandEvidence:

    def __init__(self):
        self.lock = threading.Lock()
        self.context = None
        self.identity = None
        self.last_frame = -1
        self.last_stamp = 0
        self.history = deque(maxlen=150)
        self.counters = [0, 0]
        self.active = [False, False]
        self.since = [0, 0]

    @staticmethod
    def zone(roi):
        if roi is None:
            return None
        x1, y1, x2, y2 = roi
        return [max(0, x1 - 0.06), max(0, y1 - 0.18), min(1, x2 + 0.06), min(1, y2 + 0.04)]

    def observe(self, job, pose, config):
        stamp = job['stamp']
        now = time.monotonic_ns()
        if not 0 <= now - stamp <= 1000000000:
            return None
        with self.lock:
            if job['serial'] <= self.last_frame:
                return None
            self.last_frame = job['serial']
            sensor = job['sensors']
            context = (config['revision'], sensor.get('run_id'))
            identity = pose.get('person_id')
            switched = identity is not None and self.identity is not None and (identity != self.identity)
            if context != self.context or switched:
                self.history.clear()
                self.counters = [0, 0]
                self.active = [False, False]
                self.since = [0, 0]
            if not 0 < stamp - self.last_stamp <= 300000000:
                self.counters = [0, 0]
                self.active = [False, False]
                self.since = [0, 0]
            self.context, self.last_stamp = (context, stamp)
            if identity is not None:
                self.identity = identity
            while self.history and stamp - self.history[0]['stamp_ns'] > 5000000000:
                self.history.popleft()
            area = self.zone(config['roi'])
            result = dict(revision=config['revision'], zone=area, valid=False, near=False, wrists=[], message='手腕未確認')
            if area is None:
                self.history.clear()
                result['message'] = '請先設定秤台區域'
                return result
            if job['fusion'].get('revision') != config['revision']:
                self.history.clear()
                self.counters = [0, 0]
                self.active = [False, False]
                self.since = [0, 0]
                result['message'] = '區域設定同步中'
                return result
            h, w = job['image'].shape[:2]
            wrists, near_names = ([], [])
            for slot, (index, name) in enumerate(((9, '左手腕'), (10, '右手腕'))):
                fresh = pose.get('valid') and len(pose.get('drawn', [])) == 17 and pose['drawn'][index]
                if fresh:
                    x, y, score = pose['keypoints'][index]
                    fresh = all((math.isfinite(v) for v in (x, y, score))) and score >= 0.3 and (0 <= x < w) and (0 <= y < h)
                if not fresh:
                    self.counters[slot] = 0
                    self.active[slot] = False
                    self.since[slot] = 0
                    continue
                point = [x / w, y / h]
                margin = 0.025 if self.active[slot] else 0
                inside = area[0] - margin <= point[0] <= area[2] + margin and area[1] - margin <= point[1] <= area[3] + margin
                if inside:
                    if self.counters[slot] == 0:
                        self.since[slot] = stamp
                    self.counters[slot] += 1
                    self.active[slot] = self.counters[slot] >= 2 and stamp - self.since[slot] >= 80000000
                else:
                    self.counters[slot] = 0
                    self.active[slot] = False
                    self.since[slot] = 0
                near = self.active[slot]
                wrists.append(dict(name=name, x=x, y=y, score=score, near=near))
                if near:
                    near_names.append(name)
            result.update(valid=bool(wrists), near=bool(near_names), wrists=wrists)
            if near_names:
                result['message'] = '、'.join(near_names) + '接近秤台（影像推定）'
            elif wrists:
                result['message'] = '此影格無足夠的手腕接近證據'
            if not sensor.get('usable'):
                self.history.clear()
            elif near_names:
                self.history.append(dict(stamp_ns=stamp, video_frame=job['serial'], person_id=identity, revision=config['revision'], sensor_run_id=sensor.get('run_id'), wrists=[p for p in wrists if p['near']]))
            return result

    def match(self, sensor, revision):
        stamp = sensor.get('host_monotonic_ns')
        if not isinstance(stamp, int) or stamp <= 0:
            return None
        with self.lock:
            candidates = [item for item in self.history if item['revision'] == revision and item['sensor_run_id'] == sensor.get('run_id') and (-800000000 <= item['stamp_ns'] - stamp <= 200000000)]
            if not candidates:
                return None
            item = min(candidates, key=lambda p: abs(p['stamp_ns'] - stamp))
            return dict(item, time_difference_ms=(item['stamp_ns'] - stamp) / 1000000.0)
HANDS = HandEvidence()

def emit_with_hand(self, kind, observation, sensor, frame_id, now):
    self.sequence += 1
    name = app.fusion_ui.NAMES[observation['class_id']] if observation else None
    if kind == 'load_on':
        message = '放上：' + name + '（影像推定）' if name else '放上物品（類別未確認）'
    else:
        message = '移走物品；先前辨識為' + name if name else '移走物品（類別未確認）'
    evidence = HANDS.match(sensor, self.revision)
    message += '；曾見手腕接近（影像推定）' if evidence else '；手腕線索未確認'
    source = sensor.get('last_event') or {}
    record = dict(schema=2, id=self.sequence, unix_ms=time.time_ns() // 1000000, host_monotonic_ns=now, kind=kind, message=message, observation=observation, video_frame=frame_id, roi=self.roi, sensor_run_id=sensor.get('run_id'), sensor_event=source if source.get('kind') == kind else None, sensor_observed_ns=sensor.get('host_monotonic_ns'), presence=sensor.get('presence'), temperature=sensor.get('temperature'), hand_evidence=evidence)
    self.log.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + '\n')
    self.events.appendleft({k: record[k] for k in ('id', 'unix_ms', 'kind', 'message')})
    print('互動事件：', message, flush=True)

def draw_zone(image, zone):
    if zone is None:
        return
    h, w = image.shape[:2]
    x1, y1, x2, y2 = [round(v * s) for v, s in zip(zone, (w - 1, h - 1, w - 1, h - 1))]
    color = (220, 100, 220)
    for x in range(x1, x2, 14):
        for y in (y1, y2):
            cv2.line(image, (x, y), (min(x + 7, x2), y), color, 1)
    for y in range(y1, y2, 14):
        for x in (x1, x2):
            cv2.line(image, (x, y), (x, min(y + 7, y2)), color, 1)

class ActionPublisher(stable.StablePublisher):

    def publish(self, job, pose):
        config = app.base.FUSION.config()
        hand = HANDS.observe(job, pose, config)
        if hand is None:
            return False
        image = job['image'].copy()
        draw_zone(image, hand['zone'])
        for wrist in hand['wrists']:
            if wrist['near']:
                cv2.circle(image, (round(wrist['x']), round(wrist['y'])), 10, (220, 100, 220), 2, cv2.LINE_AA)
        return super().publish(dict(job, image=image), dict(pose, hand=hand))

def dashboard_view(encoded):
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

def install():
    stable.install()
    app.base.FUSION.emit = types.MethodType(emit_with_hand, app.base.FUSION)
    app.Publisher = ActionPublisher
    original = app.install_page

    def page():
        original()
        source = app.fusion_ui.PAGE.decode('utf-8')
        edits = [('<p id="notice">', '<p id="hand" style="padding:14px;background:#223147;color:#e9b8ff">手腕未確認</p><p id="notice">'), ("put('fusion',f.message);", "put('fusion',f.message);\nconst hand=(v.pose||{}).hand;\nput('hand',!f.roi?'請先設定秤台區域':\n  v.valid&&hand&&hand.revision===f.revision?hand.message:'手腕資料未就緒');"), ("}catch(e){put('pose',", "}catch(e){put('hand','手腕資料未就緒');put('pose',"), ('紅外線溫度代表測溫模組視野內的表面。', '紫色虛線為手腕接近判斷區，僅代表影像位置接近。灰色暫留關節不參與接近判斷。紅外線溫度代表測溫模組視野內的表面。')]
        for old, new in edits:
            if source.count(old) != 1:
                raise RuntimeError('既有網頁版本不同：' + old)
            source = source.replace(old, new, 1)
        app.fusion_ui.PAGE = dashboard_view(source.encode('utf-8'))
    app.install_page = page
if __name__ == '__main__':
    try:
        install()
        print('啟用：物品存在、物件類別、手腕接近線索與表面測溫整合。', flush=True)
        app.main()
    except KeyboardInterrupt:
        print('\n展示已停止；C71 與感測器視窗繼續運行。')
    except Exception as exc:
        print('\n展示停止：', exc)
        raise SystemExit(1)
    finally:
        app.base.FUSION.close()
