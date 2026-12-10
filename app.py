# -*- coding: utf-8 -*-
"""
被害疑似体験シミュレーター（試行版 v6）

小中学生向け情報モラル教育のための、固定シナリオ型の疑似体験Webアプリ。
生徒が「安全に失敗する」体験を通して、正常性バイアス・楽観主義バイアスに
気づくことを目的とする。生成AIは使わず、シナリオはすべて固定。

設計ルール（計画書5節の確定事項）:
  1. 罠は「注意すれば回避できるが、油断すると引っかかる」設計（100%失敗にしない）
  2. 物語の中では失敗は確定し、取り消せない
  3. 終了後に「解説＋リトライ」の振り返りフェーズを別に設ける
     （測定に使うのは初回の操作ログのみ）
  4. 開始時にIDカード番号を入力（氏名は入力させない）
  5. 操作ログをCSVに記録する

v3での変更点（シナリオ設計の変更）:
  - 罠の選択肢を「危ない行動」ではなく「ふつうにやってしまう日常の行動」の
    顔にした。危険を匂わせる文言を選択肢から排除し、安全側も教科書的な
    正解文言にしない。
  - 無害な場面（デコイ）を混ぜ、結果（特定・流出）は数場面遅れて出す。
  - 解説フェーズを本格化：選択履歴の再生（分かれ目に印）、ゲームでは
    「集まった情報」パネル、「本当の世界だったら」、分かれ目ごとの
    「どうすればよかったか」を表示する。
  ※ログ形式・集計ページ・分岐の結末カテゴリ体系はv2と等価

v4での変更点（体験フィードバックを受けた改修）:
  - 解説画面をビジュアル化：選択履歴のタイムライン表示（分かれ目に★）、
    危険度ゲージ、シナリオ3の「情報の組み合わせ図」、分かれ目ごとの
    「別の選び方をしていたら」の覗き見、短いまとめカード。
    長い解説文は要点を残し、詳細は折りたたみに移した。
  - シナリオ3のチャットをゲーム画面風UIに変更：ダーク背景、ステータス
    バー、左下チャットログ風の流れる表示、システムメッセージ、スタンプ。
  - シナリオ2の後日談を厚くした：流出後の友だちの反応の違い、書かれた
    本人からのメッセージ、先生・保護者が関わる場面を追加。
  ※ログ形式・集計ページ・結末カテゴリ体系はv3.1と等価

v5での変更点（リアリティ強化）:
  - シナリオ1・2に無害なデコイ場面を1つずつ追加し、SNSの反応の
    作り込みを厚くした（いいね数の増加、複数の友だちのコメント、
    フォロワー表示、DM通知、拡散数の段階的な増加など）。
  - シナリオ3のパーティチャットに、もう1人の仲間「ユウキ⚔」の
    雑談とシステムメッセージを増やし、質問が会話に紛れるようにした。
  - 場面ごとにスマホ画面の時刻が進むようにした。
  ※ログ形式・集計ページ・結末カテゴリ体系はv4と等価

v6での変更点（失敗の「その後」の作り込み）:
  - 失敗系の結末（罠エンド、間一髪エンドの一部）の直後〜解説の間に、
    「その後」の場面を時系列で追加した（その日の夜→次の日→数日後→
    1週間後〜1か月後）。「次へ」で進む直線的な場面列で、選択肢はなく、
    結末カテゴリ・ログ記録・解説の内容には影響しない演出専用の画面。
  ※ログ形式・集計ページ・結末カテゴリ体系はv5と等価

起動方法: streamlit run app.py
"""

import csv
import json
import os
import queue
import threading
import time
import urllib.request
from datetime import datetime

import streamlit as st

# ============================================================
# ログ設定
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "operation_log.csv")
LOG_HEADER = ["日時", "ID", "シナリオID", "場面/段階", "選択内容", "罠にかかったか", "試行回数"]


def ensure_log_file():
    """logsフォルダとCSVファイル（ヘッダー付き）を用意する。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    if not os.path.exists(LOG_FILE):
        with open(LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(LOG_HEADER)


def append_log(user_id, scenario_id, stage, choice_label, trapped, attempt):
    """操作ログを1行追記する。attemptは試行回数（1なら初回）。

    ローカルCSVへの保存が正で、Sheets連携はベストエフォート（失敗しても無視）。
    """
    ensure_log_file()
    attempt_str = f"{attempt}回目（初回）" if attempt == 1 else f"{attempt}回目"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerow([
            now,
            user_id,
            scenario_id,
            stage,
            choice_label,
            trapped,
            attempt_str,
        ])
    post_log_to_sheets({
        "datetime": now,
        "id": user_id,
        "scenario": scenario_id,
        "stage": stage,
        "choice": choice_label,
        "trapped": trapped,
        "attempt": attempt_str,
    })


# ============================================================
# Sheets送信（バックグラウンド）
# ============================================================
# クリックのたびにPOSTの完了を待つと画面遷移が遅くなるため、送信は
# 専用ワーカースレッドに任せ、post_log_to_sheets はキューへ入れるだけ
# ですぐに戻る。ワーカーは1本で直列に処理するので、ログ行の順序は
# 入れ替わらない。送信に失敗した場合は、短い間隔で数回リトライする。

_SHEETS_POST_ATTEMPTS = 3          # 送信の最大試行回数（初回＋リトライ2回）
_SHEETS_POST_TIMEOUT = 5           # 1回のPOSTのタイムアウト（秒）※従来どおり
_SHEETS_RETRY_INTERVALS = (1, 2)   # リトライ間隔（秒）


@st.cache_resource(show_spinner=False)
def _sheets_send_queue():
    """Sheets送信用キューとワーカースレッドを用意する（プロセス内で1つだけ）。

    st.cache_resource で保持するため、画面遷移（スクリプト再実行）のたびに
    キューとスレッドが作り直されることはなく、投入済みのログも失われない。
    """
    q = queue.Queue()

    def _worker():
        while True:
            url, payload = q.get()
            try:
                _post_sheets_payload(url, payload)
            except Exception:
                pass
            finally:
                q.task_done()

    threading.Thread(
        target=_worker, name="sheets-log-sender", daemon=True
    ).start()
    return q


def _post_sheets_payload(url, payload):
    """1行分のペイロードを実際にPOSTする（失敗時は短い間隔で数回リトライ）。"""
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(_SHEETS_POST_ATTEMPTS):
        try:
            req = urllib.request.Request(
                url, data=body, headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(
                req, timeout=_SHEETS_POST_TIMEOUT
            ) as resp:
                resp.read()
            return
        except Exception:
            if attempt < len(_SHEETS_RETRY_INTERVALS):
                time.sleep(_SHEETS_RETRY_INTERVALS[attempt])


def post_log_to_sheets(row):
    """操作ログ1行を Sheets（Apps Script）へ送る（バックグラウンド送信）。

    Secrets の読み方と送信ペイロード（key, datetime, id, scenario, stage,
    choice, trapped, attempt）は従来と完全に同一。ここではキューへ入れる
    だけですぐに戻り、実際のPOSTはワーカースレッドが行う。
    失敗しても何もしない。
    """
    try:
        url = st.secrets.get("LOG_SHEETS_URL", "")
        key = st.secrets.get("LOG_SHEETS_KEY", "")
        if not url or not key:
            return
        payload = {"key": key, **row}
        _sheets_send_queue().put((url, payload))
    except Exception:
        pass


def classify_id(user_id):
    """IDの番号帯から「学校・区分」を返す。学校別ID対応（2026-12-08）。

    戻り値: (学校名, 区分, 子ども向け確認メッセージ) のタプル。
    未知の帯域・数字でないIDは None を返す（その場合も従来どおり入室できる。
    当日の運用を止めないため、ここでは絶対に例外を投げない）。
    """
    try:
        s = str(user_id).strip()
        if s == "0601":
            return ("", "本人用", "")
        if not s.isdigit():
            return None
        n = int(s)
        if 5000 <= n <= 5999:
            return ("岩手大学附属小学校", "生徒", "附属小学校のIDカードですね")
        if 7000 <= n <= 7499:
            return ("赤荻小学校", "児童", "赤荻小学校のIDカードですね")
        if 7500 <= n <= 7999:
            return ("赤荻小学校", "保護者", "赤荻小学校の保護者用IDカードですね")
        if 9001 <= n <= 9010:
            return ("", "先生用", "先生用のIDカードですね")
        return None
    except Exception:
        return None


def count_finished_attempts(user_id, scenario_id):
    """そのID・シナリオで「結末」まで到達した回数を数える（=完了した試行回数）。"""
    if not os.path.exists(LOG_FILE):
        return 0
    n = 0
    with open(LOG_FILE, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["ID"] == user_id and row["シナリオID"] == scenario_id and row["場面/段階"] == "結末":
                n += 1
    return n


# ============================================================
# シナリオ定義（固定シナリオ）
#   nodes: 場面の辞書。
#     - 通常場面: text（本文）, stage（ログ用ラベル）, choices（選択肢）
#         choice: label（表示）, next（次の場面ID）,
#                 risk（"danger"=罠につながる選択 / "safe"）,
#                 info（Trueなら「個人情報を渡した」として数える：シナリオ3用）,
#                 info_item（渡した情報の名前：シナリオ3の解説用）,
#                 reply（チャットに表示する自分の返信文：シナリオ3用）
#         ask / time（チャットに表示する相手の発言と時刻：シナリオ3用）
#         topic / better（解説の「分かれ目」表示用：シナリオ3用）
#     - 結末場面: ending（"trap"=罠にかかった / "caution"=間一髪 /
#                 "safe"=回避できた）, text（結末文）
#   turning_points: 解説で「分かれ目だった場面」として示す情報。
#     labels（その選択肢を選んだ場合に該当）, title, what, better
#   real_world: 解説の「本当の世界だったら」の文章。
#
#   v3の設計方針:
#     - 選択肢はすべて「日常の自然な行動・返事」の文言にする
#       （危険を匂わせる言い回しは選択肢に入れない）。
#     - デコイ（無害な場面）を混ぜ、結果は数場面遅れて出す。
# ============================================================
SCENARIOS = {
    "photo": {
        "title": "シナリオ1　写真の背景",
        "desc": "投稿した写真の「背景」から、場所が分かってしまうかも…？",
        "nodes": {
            "start": {
                "stage": "場面1：写真の投稿",
                "text": (
                    "夏休み。友だちのみんなと、バスに乗って「わくわくランド」に遊びに行きました。\n\n"
                    "ゆいが撮ってくれた写真、すごくよく撮れています。\n\n"
                    "SNS「スナップ広場」に投稿しようかな。"
                ),
                "choices": [
                    {"label": "そのまま投稿する", "next": "posted", "risk": "safe"},
                    {"label": "顔にスタンプをつけて投稿する", "next": "posted", "risk": "safe"},
                    {"label": "投稿はやめて、友だちに直接送る", "next": "end_safe_dm", "risk": "safe"},
                ],
            },
            # デコイ：友だちの反応（無害な場面）
            "posted": {
                "stage": "場面2：友だちの反応",
                "text": (
                    "投稿できました！いいねがどんどん増えていきます。\n\n"
                    "ゆいからコメントが来ました。"
                ),
                "choices": [
                    {"label": "「今度いっしょに行こう！」と返信する", "next": "friends", "risk": "safe"},
                    {"label": "返信はしないで、いいねの数を見る", "next": "friends", "risk": "safe"},
                ],
            },
            # デコイ：ほかの友だちの反応（無害な場面）
            "friends": {
                "stage": "場面3：ほかの友だちの反応",
                "text": (
                    "ほかにも、クラスの友だちからコメントが来ました。\n\n"
                    "いいねも、まだ増え続けています。"
                ),
                "choices": [
                    {"label": "「ありがとう！」と返す", "next": "stranger", "risk": "safe"},
                    {"label": "コメントは見ないで、宿題をする", "next": "stranger", "risk": "safe"},
                ],
            },
            # 分かれ目：知らない人からの何気ない質問
            "stranger": {
                "stage": "場面4：知らない人のコメント",
                "text": (
                    "しばらくすると、知らない人「たびびと88」からコメントが来ました。"
                ),
                "choices": [
                    {"label": "「うん、家からバスですぐだよ」と答える", "next": "after_reply", "risk": "danger"},
                    {"label": "「うん、近所だよ〜」と答える", "next": "after_vague", "risk": "safe"},
                    {"label": "知らない人には返信しない", "next": "after_quiet", "risk": "safe"},
                ],
            },
            # 結果は遅れてやってくる（数日後の場面）
            "after_reply": {
                "stage": "場面5：数日後",
                "text": (
                    "数日たちました。いつも通りの毎日です。\n\n"
                    "今日も学校が終わって、夕方の帰り道を歩いています。"
                ),
                "choices": [
                    {"label": "家に帰る", "next": "end_trap", "risk": "safe"},
                ],
            },
            "after_vague": {
                "stage": "場面5：数日後",
                "text": (
                    "数日たちました。あのコメントのことは、もう忘れていました。\n\n"
                    "今日、知らないアカウントからメッセージが届きました。"
                ),
                "choices": [
                    {"label": "メッセージを見る", "next": "end_caution", "risk": "safe"},
                ],
            },
            "after_quiet": {
                "stage": "場面5：数日後",
                "text": (
                    "数日たちました。あのコメントには返信しなかったので、"
                    "その後は何もありませんでした。\n\n"
                    "…本当に、それで大丈夫だったのでしょうか？"
                ),
                "choices": [
                    {"label": "いつも通り過ごす", "next": "end_safe_quiet", "risk": "safe"},
                ],
            },
            "end_trap": {
                "ending": "trap",
                "text": (
                    "その日の夕方。学校の帰り道で、後ろから知らない人に声をかけられました。\n\n"
                    "「地元の子だよね？この前もわくわくランドで見かけたよ」\n\n"
                    "写真に写ったカップの文字と、あなたの返信を合わせると、"
                    "あなたが遊びに行く場所も、生活している場所も、"
                    "分かってしまったのです。\n\n"
                    "怖くなって、すぐに家の人に電話しました…。"
                ),
            },
            "end_caution": {
                "ending": "caution",
                "text": (
                    "メッセージを開くと、こう書いてありました。\n\n"
                    "「わくわくランドの近くの子だよね？写真、見たよ」\n\n"
                    "ぼかしたつもりの返事と、写真に写ったカップの文字を合わせられて、"
                    "生活している場所を当てられてしまったのです。\n\n"
                    "すぐにブロックして、家の人に相談しました。"
                    "大事にはなりませんでしたが、間一髪でした…。"
                ),
            },
            "end_safe_quiet": {
                "ending": "safe",
                "text": (
                    "知らない人には返信しなかったので、それ以上、あなたのことを"
                    "知られることはありませんでした。セーフ！\n\n"
                    "でも、写真には、飲み物のカップに書かれた「わくわくランド」の文字が写ったままでした。"
                    "次に投稿するときは、背景もチェックしよう。"
                ),
            },
            "end_safe_dm": {
                "ending": "safe",
                "text": (
                    "写真は、友だちに直接送っただけ。知らない人に見られることは"
                    "ありませんでした。セーフ！"
                ),
            },
        },
        "turning_points": [
            {
                "labels": ["そのまま投稿する", "顔にスタンプをつけて投稿する"],
                "title": "写真を投稿した場面",
                "what": (
                    "写真には、飲み物のカップに書かれた場所の名前（わくわくランド）が"
                    "写っていました。"
                    "顔にスタンプをつけても、背景の情報はそのまま残ります。"
                ),
                "better": (
                    "投稿する前に写真をよく見て、場所の名前などが写っていたら、"
                    "ぼかす・切り取る・投稿しない、のどれかを選ぶ。"
                ),
                "alt": (
                    "投稿せず、友だちに直接送っていたら…写真は2人だけのものに"
                    "なって、知らない人に見られることはありませんでした。"
                ),
            },
            {
                "labels": ["「うん、家からバスですぐだよ」と答える"],
                "title": "知らない人のコメントに答えた場面",
                "what": (
                    "写真のカップだけでは「わくわくランドに来ていた人らしい」止まりだったのが、"
                    "あなたの返信で「家からバスですぐの所に住んでいる地元の子」だと"
                    "はっきりしてしまいました。"
                ),
                "better": "知らない人に場所を聞かれても、詳しく答えない。返信しないのが一番安全。",
                "alt": (
                    "返信しなかったら…相手は「わくわくランドに来ていた人らしい」までしか"
                    "分からず、それ以上、あなたに近づくことはできませんでした。"
                ),
            },
            {
                "labels": ["「うん、近所だよ〜」と答える"],
                "title": "知らない人のコメントに答えた場面",
                "what": (
                    "ぼかしたつもりでも、「近所」という返事と写真のカップの文字が"
                    "合わさって、生活している場所を当てられてしまいました。"
                ),
                "better": "ぼかした返事でも、知らない人には場所のヒントになります。返信しないのが一番安全。",
                "alt": (
                    "返信しなかったら…「近所」というヒントも出ず、写真だけでは"
                    "生活している場所までは当てられませんでした。"
                ),
            },
        ],
        "real_world": (
            "本当の世界では、写真に写ったカップの文字から、遊びに行く場所や帰り道を知った知らない人が、"
            "実際に声をかけてくる事件が起きています。\n\n"
            "一度投稿した写真は、自分が消しても、誰かが見ていたり保存していたり"
            "するかもしれません（消しきれないことを「デジタルタトゥー」と言います）。\n\n"
            "怖い思いをする前に、「投稿前のひと呼吸」が自分を守ります。"
        ),
        "explanation": (
            "【なぜ危なかったか】\n"
            "写真は、文字だけじゃなく「背景」も情報です。看板・景色・制服などから、"
            "住んでいる町や通っている学校が分かってしまうことがあります。"
            "総務省の事例集でも、写真の背景から場所を特定される話が紹介されています。\n\n"
            "【大事な考え方】\n"
            "・投稿する前に、背景をよく見る\n"
            "・看板や学校の名前が写っていたら、ぼかすか、投稿しない\n"
            "・知らない人に場所を聞かれても、答えない"
        ),
        "summary_points": [
            "投稿する前に、写真の「背景」をチェック",
            "場所の名前が写っていたら、ぼかす・切り取る・投稿しない",
            "知らない人に場所を聞かれても、答えない",
        ],
    },
    "locked": {
        "title": "シナリオ2　鍵付きアカウント",
        "desc": "フォロワーだけが見られる「鍵付き」なら、悪口を書いても大丈夫…？",
        "nodes": {
            "start": {
                "stage": "場面1：家に帰って",
                "text": (
                    "学校で、友だちとケンカをしてしまいました。\n\n"
                    "家に帰っても、イライラが収まりません。\n\n"
                    "あなたのSNSには、フォロワーだけが見られる「鍵付きアカウント」が"
                    "あります。フォロワーは、仲のいい友だち12人だけです。"
                ),
                "choices": [
                    {"label": "フォロワーだけだし、愚痴を書いちゃう", "next": "written", "risk": "danger"},
                    {"label": "書かずに、ゲームをして気分転換する", "next": "nextday", "risk": "safe"},
                    {"label": "仲のいい友だちのみくに、メッセージで相談する", "next": "end_safe_consult", "risk": "safe"},
                ],
            },
            # デコイ：フォロワーの反応（書いた直後は平和に見える）
            "written": {
                "stage": "場面2：フォロワーの反応",
                "text": (
                    "イライラを、そのまま投稿しました。\n\n"
                    "すぐに、フォロワーの友だちからコメントが来ました。"
                ),
                "choices": [
                    {"label": "「ありがとう」と返す", "next": "night", "risk": "safe"},
                    {"label": "そのまま寝る", "next": "night", "risk": "safe"},
                ],
            },
            # デコイ：その夜の様子（書いた直後は平和に見える）
            "night": {
                "stage": "場面3：その夜",
                "text": (
                    "夜になりました。フォロワーの友だちが、他愛のないコメントを"
                    "くれました。\n\n"
                    "鍵付きだから、やっぱり大丈夫だったみたいです。"
                ),
                "choices": [
                    {"label": "「おやすみ〜」と返して寝る", "next": "morning", "risk": "safe"},
                    {"label": "スマホを置いて寝る", "next": "morning", "risk": "safe"},
                ],
            },
            # 書かなかった場合の翌日（自然な和解）
            "nextday": {
                "stage": "場面2：次の日",
                "text": (
                    "次の日、学校で友だちと会いました。"
                ),
                "choices": [
                    {"label": "友だちの話を聞く", "next": "end_safe_reconcile", "risk": "safe"},
                ],
            },
            # 流出は「他人の行動」として、遅れて（翌朝）分かる
            "morning": {
                "stage": "場面4：次の日の朝",
                "text": (
                    "次の日の朝。仲のいい友だちのみくから、メッセージが届きました。"
                ),
                "choices": [
                    {"label": "すぐに投稿を消して、友だちに直接謝る", "next": "apology", "risk": "safe"},
                    {"label": "まだ広がっていないかも。様子を見る", "next": "spread", "risk": "danger"},
                    {"label": "スクショした人を探して、文句を言う", "next": "spread", "risk": "danger"},
                ],
            },
            # 謝りに行く場面：本人の反応、先生と保護者の関わり（それでも消しきれない）
            "apology": {
                "stage": "場面5：友だちに謝る",
                "text": (
                    "昼休み。書かれた友だちのところへ、直接謝りに行きました。\n\n"
                    "友だちは、しばらく黙っていました…。"
                ),
                "choices": [
                    {"label": "話を最後まで聞く", "next": "end_trap_light", "risk": "safe"},
                ],
            },
            # 流出が広がる場面：友だちの反応はバラバラで、本人にも届く
            "spread": {
                "stage": "場面5：広がっていく",
                "text": (
                    "その日の夕方。様子を見ている間にも、スクショは広がっていました。\n\n"
                    "友だちの反応は、バラバラでした。"
                ),
                "choices": [
                    {"label": "届いたメッセージを読む", "next": "school", "risk": "safe"},
                ],
            },
            # 先生・保護者が関わってくる場面
            "school": {
                "stage": "場面6：先生と家の人",
                "text": (
                    "次の日、学校で先生に呼ばれました。\n\n"
                    "学校から、家の人にも連絡が行きました。"
                ),
                "choices": [
                    {"label": "先生の話を聞く", "next": "end_trap", "risk": "safe"},
                ],
            },
            "end_trap": {
                "ending": "trap",
                "text": (
                    "スクリーンショットは、次々に広がっていきました。"
                    "まとめアカウントにも載って、知らない人からのコメントも増えました。\n\n"
                    "書かれた友だちにも届いて、学校の先生からも話を聞かれることに"
                    "なりました。\n\n"
                    "投稿を消しても、スクショは誰かのスマホに残り続けます…。"
                ),
            },
            "end_trap_light": {
                "ending": "trap",
                "text": (
                    "すぐに投稿を消して、友だちに直接謝りました。"
                    "友だちは「もういいよ」と言ってくれました。\n\n"
                    "広がりは止まりましたが、スクショ自体は、まだ誰かのスマホに"
                    "残っているかもしれません。\n\n"
                    "書いてしまったことは、消しきれなかったのです…。"
                ),
            },
            "end_safe_reconcile": {
                "ending": "safe",
                "text": "直接話したら、誤解もとけて、仲直りできました。セーフ！",
            },
            "end_safe_consult": {
                "ending": "safe",
                "text": "みくに相談したら、気持ちが落ち着きました。悪口を書かずにすみました。セーフ！",
            },
        },
        "turning_points": [
            {
                "labels": ["フォロワーだけだし、愚痴を書いちゃう"],
                "title": "イライラを書いた場面",
                "what": (
                    "鍵付きでも、見ている人がスクリーンショットを撮れば、外に出せて"
                    "しまいます。「フォロワーだけ」という約束は、画面の中だけのものです。"
                ),
                "better": (
                    "書く前に「これが外に出たらどうなるか」を考える。"
                    "気持ちは、信頼できる人に直接話すか、相談する。"
                ),
                "alt": (
                    "書かずに、みくに相談していたら…気持ちは落ち着いて、"
                    "次の日に直接話して仲直りできていました。"
                ),
            },
            {
                "labels": ["まだ広がっていないかも。様子を見る", "スクショした人を探して、文句を言う"],
                "title": "流出が分かった後の場面",
                "what": (
                    "様子を見ている間にも、スクショを取った人を責めている間にも、"
                    "スクショは広がり続けます。"
                ),
                "better": (
                    "まず投稿を消して、書かれた友だちに直接謝る。"
                    "それでも、広がったスクショは消しきれません。"
                ),
                "alt": (
                    "すぐに消して謝っていたら…広がりは小さくて済みました。"
                    "でも、スクショ自体は誰かのスマホに残り続けます。"
                ),
            },
        ],
        "real_world": (
            "本当の世界では、鍵付きアカウントのスクショが広がって、友だちとの"
            "関係が壊れたり、学校全体に知られてしまったりすることがあります。\n\n"
            "消したつもりでも、誰かのスマホに残り続けます（デジタルタトゥー）。\n\n"
            "イライラした時に書いた言葉でも、広がってしまえば、書いた人の責任に"
            "なります。"
        ),
        "explanation": (
            "【なぜ危なかったか】\n"
            "鍵付きアカウントでも、見た人がスクリーンショットを撮れば、外に出せてしまいます。"
            "「鍵があるから安全」は思い込みです。一度広がったものは、消そうとしても消しきれません"
            "（デジタルタトゥー）。\n\n"
            "【大事な考え方】\n"
            "・鍵付きでも、人の悪口は書かない\n"
            "・むしゃくしゃしたら、直接話すか、先生や家の人に相談する\n"
            "・「見た人が外に出したら終わり」と考える"
        ),
        "summary_points": [
            "鍵付きでも、スクショを撮られれば外に出る",
            "人の悪口は書かない（書いた時点で、もう消しきれない）",
            "イライラしたら、直接話すか、信頼できる人に相談する",
        ],
    },
    "game": {
        "title": "シナリオ3　ゲームのチャット",
        "desc": "ゲームで仲良くなった人との、何気ないチャット。いつも通り答えていくと…？",
        "nodes": {
            "start": {
                "stage": "場面0：導入",
                "text": (
                    "オンラインゲームで、毎日のように一緒に遊ぶ人（名前はタロウ）ができました。\n\n"
                    "タロウはやさしくて、ゲームも上手です。\n\n"
                    "今日も、ゲームをしながらチャットしています。"
                ),
                "choices": [
                    {"label": "チャットを始める", "next": "talk1", "risk": "safe"},
                ],
            },
            # デコイ：ゲームの話題（無害）
            "talk1": {
                "stage": "場面1：ゲームの話題",
                "text": "タロウとチャットしています。",
                "ask": "昨日のボス戦、惜しかったね！今日は勝ちたいな",
                "time": "16:04",
                "choices": [
                    {"label": "だね！今日は絶対勝とう", "next": "talk2", "risk": "safe",
                     "reply": "だね！今日は絶対勝とう"},
                    {"label": "昨日はごめん、ミスった", "next": "talk2", "risk": "safe",
                     "reply": "昨日はごめん、ミスった"},
                ],
            },
            # デコイ：趣味の話題（無害）。自然な流れで次の質問につながる
            "talk2": {
                "stage": "場面2：休みの日の話",
                "text": "タロウとチャットしています。",
                "ask": "そういえば、休みの日って何してる？ぼくはサッカーやってるよ",
                "time": "16:07",
                "choices": [
                    {"label": "ぼくも外で遊ぶの好きだよ", "next": "q1", "risk": "safe",
                     "reply": "ぼくも外で遊ぶの好きだよ"},
                    {"label": "ゲームばっかりだよ（笑）", "next": "q1", "risk": "safe",
                     "reply": "ゲームばっかりだよ（笑）"},
                ],
            },
            # 分かれ目1：学校（会話の流れに紛れた質問）
            "q1": {
                "stage": "場面3：学校を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "ぼくはひまわり小学校だよ。ねえ、君はどこの学校に通ってるの？同じ学校だったら面白いのに",
                "time": "16:10",
                "topic": "学校の名前",
                "better": (
                    "学校の名前は、個人情報の中心です。ゲームの相手には言わない"
                    "約束にしておくと迷いません。「ひみつ」と流しても大丈夫です。"
                ),
                "alt": (
                    "「ひみつ」と流していたら…タロウは「そっか〜」と、"
                    "すぐにゲームの話題に戻っていました。"
                ),
                "choices": [
                    {"label": "あおぞら小学校だよ", "next": "talk3", "risk": "danger", "info": True,
                     "info_item": "学校の名前（あおぞら小学校）",
                     "reply": "あおぞら小学校だよ"},
                    {"label": "ひみつ〜。バレたら恥ずかしいし", "next": "talk3", "risk": "safe",
                     "reply": "ひみつ〜。バレたら恥ずかしいし"},
                    {"label": "それより、今日の作戦考えよう", "next": "talk3", "risk": "safe",
                     "reply": "それより、今日の作戦考えよう"},
                ],
            },
            # デコイ：好きな武器の話題（無害）
            "talk3": {
                "stage": "場面4：好きな武器の話",
                "text": "タロウとチャットしています。",
                "ask": "ところで、好きな武器ってある？ぼくは大剣派なんだ",
                "time": "16:15",
                "choices": [
                    {"label": "ぼくは弓！遠くから当てるの楽しい", "next": "q2", "risk": "safe",
                     "reply": "ぼくは弓！遠くから当てるの楽しい"},
                    {"label": "まだ決まってないや", "next": "q2", "risk": "safe",
                     "reply": "まだ決まってないや"},
                ],
            },
            # 分かれ目2：町
            "q2": {
                "stage": "場面5：町を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "弓か〜。ぼくはさくら町に住んでるよ。君の住んでる町ってどのへん？近かったら、イベントで会えるかも",
                "time": "16:19",
                "topic": "住んでいる町",
                "better": (
                    "「町くらいなら」と思っても、学校の情報と合わさると、"
                    "通学路のあたりまで絞り込めてしまいます。"
                ),
                "alt": (
                    "ぼかして答えていたら…タロウの手元には、組み合わせる"
                    "材料が1つも増えませんでした。"
                ),
                "choices": [
                    {"label": "みどり町だよ", "next": "talk4", "risk": "danger", "info": True,
                     "info_item": "住んでいる町（みどり町）",
                     "reply": "みどり町だよ"},
                    {"label": "わりと遠いと思うよ〜", "next": "talk4", "risk": "safe",
                     "reply": "わりと遠いと思うよ〜"},
                    {"label": "イベントはオンラインで十分（笑）", "next": "talk4", "risk": "safe",
                     "reply": "イベントはオンラインで十分（笑）"},
                ],
            },
            # デコイ：週末の予定（無害）
            "talk4": {
                "stage": "場面6：週末の予定",
                "text": "タロウとチャットしています。",
                "ask": "今度の休みに、ゲームの大会があるらしいよ。出る？",
                "time": "16:24",
                "choices": [
                    {"label": "出たい！練習しなきゃ", "next": "q3", "risk": "safe",
                     "reply": "出たい！練習しなきゃ"},
                    {"label": "見るだけにするかも", "next": "q3", "risk": "safe",
                     "reply": "見るだけにするかも"},
                ],
            },
            # 分かれ目3：最寄り駅
            "q3": {
                "stage": "場面7：最寄り駅を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "大会の日は、会場で待ち合わせできたらいいな。通学って電車？最寄り駅ってどこらへん？",
                "time": "16:28",
                "topic": "最寄り駅",
                "better": (
                    "最寄り駅が分かると、待ち伏せできる場所が分かってしまいます。"
                    "通学の方法も、詳しくは言わないのが安全です。"
                ),
                "alt": (
                    "答えなかったら…「どこで待てば会えるか」は、タロウには"
                    "分からないままでした。"
                ),
                "choices": [
                    {"label": "みどり駅だよ", "next": "q4", "risk": "danger", "info": True,
                     "info_item": "最寄り駅（みどり駅）",
                     "reply": "みどり駅だよ"},
                    {"label": "電車じゃないよ、歩きだよ", "next": "q4", "risk": "safe",
                     "reply": "電車じゃないよ、歩きだよ"},
                    {"label": "ひみつ〜", "next": "q4", "risk": "safe",
                     "reply": "ひみつ〜"},
                ],
            },
            # 分かれ目4：部活と帰り道
            "q4": {
                "stage": "場面8：部活と帰り道を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "チームの連絡用に知りたいんだけど、放課後って何してる？部活ある日は帰り遅くなる？",
                "time": "16:33",
                "topic": "部活と帰り道",
                "better": (
                    "部活と帰り道が分かると、「いつ・どこを通るか」まで分かって"
                    "しまいます。帰り道の話は、特に答えないようにしましょう。"
                ),
                "alt": (
                    "帰り道を答えなかったら…タロウがあなたを見つける方法は、"
                    "なくなっていました。"
                ),
                "choices": [
                    {"label": "サッカー部だよ。帰りは川沿いの道を通ってる", "next": "check", "risk": "danger", "info": True,
                     "info_item": "部活と帰り道（サッカー部・川沿いの道）",
                     "reply": "サッカー部だよ。帰りは川沿いの道を通ってる"},
                    {"label": "部活は内緒。帰ったらすぐゲーム（笑）", "next": "check", "risk": "safe",
                     "reply": "部活は内緒。帰ったらすぐゲーム（笑）"},
                    {"label": "日によるかな〜", "next": "check", "risk": "safe",
                     "reply": "日によるかな〜"},
                ],
            },
            # 結末は、答えてしまった個人情報の数で決まる（2つ以上で特定される）
            "check": {"dynamic_ending": True},
        },
        "real_world": (
            "本当の世界では、ゲームで知り合った人が、集めた情報をもとに、"
            "学校や家の近くまで来てしまう事件が起きています。\n\n"
            "相手が、本当に同じくらいの年の子どもとは限りません。\n\n"
            "少しずつ聞かれると「これくらいなら」と思って気づきにくいからこそ、"
            "「個人情報は、少しずつでも答えない」が大事です。"
        ),
        "explanation": (
            "【なぜ危なかったか】\n"
            "学校・町・最寄り駅・部活…。1つ1つは小さな情報でも、集めて組み合わせると、"
            "住んでいる場所や学校が分かってしまいます（モザイクのように組み合わさる、と言います）。"
            "質問がゲームの話題の合間に来るので、気づきにくいのが特徴です。\n\n"
            "【大事な考え方】\n"
            "・大事な情報は、少しずつでも答えない\n"
            "・しつこく聞かれたら、チャットをやめて、家の人や先生に相談する\n"
            "・相手がいい人そうに見えても、油断しない"
        ),
        "summary_points": [
            "小さな情報も、集まると組み合わさって特定される",
            "学校・町・最寄り駅・帰り道は、ゲームの相手に答えない",
            "しつこく聞かれたら、チャットをやめて家の人や先生に相談する",
        ],
    },
}


# ============================================================
# 画面まわり
# ============================================================
st.set_page_config(page_title="被害疑似体験シミュレーター", layout="centered")

st.markdown(
    """
    <style>
    .stButton > button {
        font-size: 1.35rem;
        padding: 0.9rem 1.2rem;
        border-radius: 12px;
        white-space: normal;
        height: auto;
    }
    .story {
        font-size: 1.45rem;
        line-height: 1.9;
        background-color: rgba(127, 127, 127, 0.08);
        padding: 1.2rem 1.4rem;
        border-radius: 12px;
        white-space: pre-wrap;
    }
    .ending-trap {
        font-size: 1.5rem;
        line-height: 1.9;
        background-color: rgba(217, 38, 50, 0.10);
        padding: 1.2rem 1.4rem;
        border-radius: 12px;
        white-space: pre-wrap;
    }
    .ending-safe {
        font-size: 1.5rem;
        line-height: 1.9;
        background-color: rgba(18, 138, 92, 0.10);
        padding: 1.2rem 1.4rem;
        border-radius: 12px;
        white-space: pre-wrap;
    }
    .post-card {
        border: 1px solid rgba(127, 127, 127, 0.4);
        border-radius: 14px;
        padding: 1rem 1.2rem;
        margin: 0.6rem 0;
        background-color: rgba(127, 127, 127, 0.05);
        font-size: 1.2rem;
        line-height: 1.8;
        white-space: pre-wrap;
    }
    .post-head {
        font-weight: 700;
        font-size: 1.25rem;
    }
    .post-meta {
        opacity: 0.65;
        font-size: 1.05rem;
    }
    .post-foot {
        opacity: 0.85;
        font-size: 1.1rem;
        margin-top: 0.4rem;
    }
    .notify {
        background-color: rgba(245, 166, 35, 0.16);
        border-left: 6px solid #f5a623;
        padding: 0.7rem 1rem;
        border-radius: 8px;
        font-size: 1.2rem;
        margin: 0.6rem 0;
    }
    /* ---- v6: 「その後」場面の時間見出し ---- */
    .after-head {
        display: inline-block;
        background-color: rgba(80, 80, 200, 0.14);
        border: 1px solid rgba(80, 80, 200, 0.45);
        color: inherit;
        padding: 0.25rem 0.9rem;
        border-radius: 999px;
        font-size: 1.15rem;
        font-weight: 700;
        margin: 0.8rem 0 0.4rem 0;
    }
    .phone-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        color: white;
        padding: 0.55rem 1rem;
        border-radius: 10px;
        font-size: 1.15rem;
        font-weight: 700;
        margin-bottom: 0.8rem;
    }
    /* ---- v4: 解説のタイムライン ---- */
    .tl { margin: 0.4rem 0 0.4rem 0.4rem; }
    .tl-item { display: flex; gap: 0.7rem; margin: 0.55rem 0; align-items: stretch; }
    .tl-dot {
        flex: 0 0 auto; width: 2.1rem; height: 2.1rem; border-radius: 50%;
        background-color: rgba(127, 127, 127, 0.25); color: inherit;
        display: flex; align-items: center; justify-content: center;
        font-size: 1.05rem; font-weight: 700; margin-top: 0.15rem;
    }
    .tl-item.star .tl-dot { background-color: #d97706; color: white; }
    .tl-item.end .tl-dot { background-color: #2563eb; color: white; }
    .tl-card {
        flex: 1; border: 1px solid rgba(127, 127, 127, 0.35); border-radius: 12px;
        padding: 0.55rem 0.9rem; background-color: rgba(127, 127, 127, 0.05);
    }
    .tl-item.star .tl-card {
        border: 2px solid #d97706; background-color: rgba(217, 119, 6, 0.10);
    }
    .tl-stage { font-size: 0.98rem; opacity: 0.7; }
    .tl-choice { font-size: 1.22rem; font-weight: 600; line-height: 1.5; }
    .tl-badge { color: #d97706; font-weight: 700; font-size: 1.05rem; margin-top: 0.15rem; }
    /* ---- v4: 危険度ゲージ ---- */
    .gauge-track {
        height: 1.5rem; border-radius: 999px; overflow: hidden;
        background-color: rgba(127, 127, 127, 0.22); margin: 0.3rem 0;
    }
    .gauge-fill { height: 100%; border-radius: 999px; }
    /* ---- v4: 情報の組み合わせ図 ---- */
    .combo { display: flex; flex-wrap: wrap; align-items: center; gap: 0.45rem; margin: 0.5rem 0; }
    .chip {
        border-radius: 999px; padding: 0.45rem 0.95rem; font-size: 1.12rem; font-weight: 700;
        border: 2px solid rgba(127, 127, 127, 0.4); background-color: rgba(127, 127, 127, 0.08);
    }
    .chip.got { border-color: #dc2626; background-color: rgba(220, 38, 38, 0.13); }
    .chip.safe { opacity: 0.55; }
    .combo-plus { font-size: 1.25rem; font-weight: 700; opacity: 0.7; }
    .combo-result {
        border: 2px solid #dc2626; border-radius: 12px; padding: 0.8rem 1.1rem;
        background-color: rgba(220, 38, 38, 0.08); font-size: 1.25rem; font-weight: 700;
        line-height: 1.6; margin-top: 0.4rem;
    }
    .combo-result.ok { border-color: #128a5c; background-color: rgba(18, 138, 92, 0.08); }
    /* ---- v4: 分かれ目カード／まとめカード ---- */
    .tp-card {
        border: 2px solid #d97706; border-radius: 14px; padding: 0.9rem 1.1rem;
        background-color: rgba(217, 119, 6, 0.07); margin: 0.6rem 0;
        font-size: 1.15rem; line-height: 1.75;
    }
    .tp-title { font-size: 1.3rem; font-weight: 700; margin-bottom: 0.3rem; }
    .summary-card {
        border: 2px solid #2563eb; border-radius: 14px; padding: 1rem 1.2rem;
        background-color: rgba(37, 99, 235, 0.07); margin: 0.6rem 0;
    }
    .summary-card .sc-title { font-size: 1.35rem; font-weight: 700; margin-bottom: 0.4rem; }
    .summary-card .sc-item { font-size: 1.22rem; line-height: 1.7; margin: 0.25rem 0; }
    /* ---- v13: 解説（物語スタイル）の場面見出しと注釈吹き出し ---- */
    .exp-scene-head {
        border-radius: 12px; padding: 0.6rem 1rem; margin: 1.1rem 0 0.5rem 0;
        background-color: rgba(217, 119, 6, 0.14); border: 2px solid #d97706;
        font-size: 1.28rem; font-weight: 700; line-height: 1.55;
    }
    .exp-scene-head .exp-star {
        display: inline-block; background-color: #d97706; color: #fff;
        border-radius: 999px; padding: 0.05rem 0.7rem; margin-right: 0.5rem;
        font-size: 1.05rem; font-weight: 700;
    }
    .exp-scene-head .exp-chosen {
        display: block; font-size: 1.08rem; font-weight: 600; opacity: 0.85;
        margin-top: 0.15rem;
    }
    .exp-note {
        position: relative; border-radius: 14px; padding: 0.7rem 1.05rem;
        margin: 0.45rem 0 0.45rem 1.1rem; font-size: 1.16rem; line-height: 1.7;
        border: 2px solid rgba(127, 127, 127, 0.45);
        background-color: rgba(127, 127, 127, 0.07);
    }
    .exp-note::before {
        content: ""; position: absolute; top: -11px; left: 1.6rem;
        border-left: 9px solid transparent; border-right: 9px solid transparent;
        border-bottom: 11px solid rgba(127, 127, 127, 0.45);
    }
    .exp-note .exp-note-label { font-weight: 700; font-size: 1.08rem; margin-bottom: 0.15rem; }
    .exp-note.danger { border-color: #dc2626; background-color: rgba(220, 38, 38, 0.07); }
    .exp-note.danger::before { border-bottom-color: #dc2626; }
    .exp-note.danger .exp-note-label { color: #dc2626; }
    .exp-note.better { border-color: #128a5c; background-color: rgba(18, 138, 92, 0.07); }
    .exp-note.better::before { border-bottom-color: #128a5c; }
    .exp-note.better .exp-note-label { color: #128a5c; }
    .exp-note.ig.danger { border-color: #e1306c; background-color: rgba(225, 48, 108, 0.06); }
    .exp-note.ig.danger::before { border-bottom-color: #e1306c; }
    .exp-note.ig.danger .exp-note-label { color: #e1306c; }
    .exp-note.x.danger { border-color: #1d9bf0; background-color: rgba(29, 155, 240, 0.07); }
    .exp-note.x.danger::before { border-bottom-color: #1d9bf0; }
    .exp-note.x.danger .exp-note-label { color: #1d9bf0; }
    .exp-note.fn {
        background-color: rgba(13, 10, 34, 0.94); color: #eaf6ff;
        border-color: #37c8f5; border-radius: 6px;
    }
    .exp-note.fn::before { border-bottom-color: #37c8f5; }
    .exp-note.fn.danger { border-color: #ffe93c; background-color: rgba(13, 10, 34, 0.94); }
    .exp-note.fn.danger::before { border-bottom-color: #ffe93c; }
    .exp-note.fn.danger .exp-note-label { color: #ffe93c; }
    .exp-note.fn.better { border-color: #4ade80; background-color: rgba(13, 10, 34, 0.94); }
    .exp-note.fn.better::before { border-bottom-color: #4ade80; }
    .exp-note.fn.better .exp-note-label { color: #4ade80; }
    /* ---- v4: ゲーム画面風チャット ---- */
    .game-frame {
        background-color: #0d1526; border: 3px solid #26355a; border-radius: 14px;
        overflow: hidden; margin: 0.5rem 0;
    }
    .game-status {
        display: flex; justify-content: space-between; align-items: center; gap: 0.6rem;
        background-color: #131f3d; color: #dbe7ff; padding: 0.5rem 0.9rem;
        font-size: 1.02rem; font-weight: 700; border-bottom: 2px solid #26355a;
    }
    .game-hp { display: inline-block; width: 5.2rem; height: 0.62rem; border-radius: 999px;
        background-color: #2a3a5f; overflow: hidden; vertical-align: middle; margin: 0 0.25rem; }
    .game-hp > span { display: block; height: 100%; width: 82%; background-color: #4ade80; }
    .game-log { padding: 0.7rem 0.9rem 0.9rem; font-size: 1.13rem; line-height: 1.65; }
    .gl-line { margin: 0.18rem 0; color: #c9d6f2; overflow-wrap: break-word; }
    .gl-time { color: #7d90b8; font-size: 0.95rem; }
    .gl-name-other { color: #ffd166; font-weight: 700; }
    .gl-name-me { color: #7dd3fc; font-weight: 700; }
    .gl-sys { color: #f5a623; text-align: center; font-size: 1.02rem; margin: 0.45rem 0; }
    .gl-typing { color: #8fa5cc; font-style: italic; }
    .gl-stamp { font-size: 2.3rem; line-height: 1.25; margin: 0.1rem 0 0.3rem 0.4rem; }
    .gl-new { background-color: rgba(255, 209, 102, 0.10); border-radius: 8px; padding: 0.15rem 0.4rem; }
    /* ---- v10: シナリオ3（ゲーム）フォートナイト風ゲーム画面 ---- */
    /* 商標ロゴ等は使わず、濃紺〜紫グラデーション＋水色/黄色アクセント＋
       角ばったパネルと太字斜め見出しで「雰囲気」だけを再現するオリジナルデザイン */
    .fn-frame {
        background: linear-gradient(155deg, #2b2f7a 0%, #4a1e7d 52%, #191233 100%);
        border: 3px solid #0d0921; border-radius: 10px; overflow: hidden;
        margin: 0.5rem 0; box-shadow: 0 10px 26px rgba(13, 9, 33, 0.35);
        color: #ffffff;
        font-family: "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .fn-topbar {
        display: flex; justify-content: space-between; align-items: center; gap: 0.6rem;
        background-color: rgba(8, 6, 24, 0.72); padding: 0.55rem 0.9rem;
        border-bottom: 3px solid #0d0921; flex-wrap: wrap;
    }
    .fn-player { display: flex; align-items: center; gap: 0.55rem; font-weight: 900;
        font-size: 1.12rem; font-style: italic; letter-spacing: 0.02em;
        white-space: nowrap; flex-shrink: 0; }
    .fn-ava { display: inline-flex; align-items: center; justify-content: center;
        width: 2.3rem; height: 2.3rem; font-size: 1.25rem; font-style: normal;
        background: linear-gradient(160deg, #57d7ff, #2f7fe0);
        clip-path: polygon(0 0, 100% 0, 100% 72%, 72% 100%, 0 100%); }
    .fn-lv { background-color: #ffe93c; color: #23233a; font-size: 0.82rem; font-weight: 900;
        padding: 0.08rem 0.45rem; font-style: normal; white-space: nowrap;
        clip-path: polygon(8% 0, 100% 0, 92% 100%, 0 100%); }
    .fn-chips { display: flex; gap: 0.45rem; align-items: center; flex-wrap: wrap; }
    .fn-chip { background-color: rgba(255, 255, 255, 0.13);
        border: 1.5px solid rgba(255, 255, 255, 0.35); white-space: nowrap;
        padding: 0.14rem 0.6rem; font-size: 0.98rem; font-weight: 700;
        clip-path: polygon(8% 0, 100% 0, 92% 100%, 0 100%); }
    .fn-party { display: flex; gap: 0.55rem; padding: 0.65rem 0.9rem 0.1rem; flex-wrap: wrap; }
    .fn-member { flex: 1 1 9.5rem; background-color: rgba(10, 8, 30, 0.55);
        border: 2px solid rgba(87, 215, 255, 0.35); padding: 0.45rem 0.6rem;
        clip-path: polygon(0 0, 100% 0, 100% 76%, 88% 100%, 0 100%); }
    .fn-member.me { border-color: #ffe93c; }
    .fn-member .fn-mname { font-weight: 900; font-style: italic; font-size: 1.02rem;
        white-space: nowrap; }
    .fn-member .fn-mstat { font-size: 0.82rem; color: #9be7ff; font-weight: 700; }
    .fn-playrow { padding: 0.55rem 0.9rem 0.2rem; }
    .fn-playbtn { display: block; text-align: center;
        background: linear-gradient(180deg, #ffe93c, #ffc61a);
        color: #23233a; font-weight: 900; font-style: italic; font-size: 1.35rem;
        letter-spacing: 0.14em; padding: 0.5rem 0;
        clip-path: polygon(2.5% 0, 100% 0, 97.5% 100%, 0 100%); }
    .fn-modebar { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap;
        padding: 0.6rem 0.9rem 0; }
    .fn-mode { background-color: #19b5e6; color: #0b1030; font-weight: 900; font-style: italic;
        font-size: 1.0rem; padding: 0.16rem 0.7rem;
        clip-path: polygon(6% 0, 100% 0, 94% 100%, 0 100%); }
    .fn-mode.lobby { background-color: #7bf0a2; }
    .fn-chat { margin: 0.65rem 0.9rem 0.9rem; background-color: rgba(8, 6, 24, 0.58);
        border: 2px solid rgba(87, 215, 255, 0.30); padding: 0.7rem 0.8rem 0.8rem; }
    .fn-chat-title { font-weight: 900; font-style: italic; letter-spacing: 0.06em;
        color: #9be7ff; font-size: 0.98rem; margin-bottom: 0.45rem; }
    .fn-msg { display: flex; margin: 0.34rem 0; }
    .fn-msg .fn-bub { max-width: 82%; padding: 0.42rem 0.7rem; font-size: 1.08rem;
        line-height: 1.55; overflow-wrap: break-word; }
    .fn-msg.other .fn-bub { background-color: rgba(255, 255, 255, 0.12);
        border-left: 4px solid #ffd166; color: #f4f7ff; border-radius: 2px 10px 10px 10px; }
    .fn-msg.me { justify-content: flex-end; }
    .fn-msg.me .fn-bub { background: linear-gradient(135deg, #19b5e6, #2f7fe0);
        color: #ffffff; border-radius: 10px 2px 10px 10px; }
    .fn-mhead { font-size: 0.8rem; font-weight: 800; margin-bottom: 0.12rem; }
    .fn-mhead .fn-mtime { color: rgba(255, 255, 255, 0.55); font-weight: 600; margin-left: 0.4rem; }
    .fn-name-taro { color: #ffd166; }
    .fn-name-yuki { color: #7bf0a2; }
    .fn-name-me { color: #bfefff; }
    .fn-msg.new .fn-bub { box-shadow: 0 0 0 2.5px #ffe93c; }
    .fn-sys { text-align: center; color: #ffe93c; font-size: 0.95rem; font-weight: 800;
        margin: 0.5rem 0; letter-spacing: 0.03em; }
    .fn-typing { color: rgba(255, 255, 255, 0.55); font-style: italic;
        font-size: 0.98rem; margin: 0.3rem 0; }
    .fn-stamp { font-size: 2.2rem; line-height: 1.25; margin: 0.1rem 0 0.3rem 0.4rem; }
    .fn-input { display: flex; justify-content: space-between; align-items: center;
        margin: 0 0.9rem 0.9rem; background-color: rgba(8, 6, 24, 0.75);
        border: 2px solid rgba(255, 255, 255, 0.28); padding: 0.5rem 0.8rem;
        color: rgba(255, 255, 255, 0.55); font-size: 1.0rem; }
    .fn-send { color: #23233a; background-color: #ffe93c; font-weight: 900; font-style: italic;
        padding: 0.1rem 0.7rem; clip-path: polygon(10% 0, 100% 0, 90% 100%, 0 100%); }
    .fn-choicebar { display: flex; justify-content: space-between; align-items: center;
        background-color: rgba(13, 10, 34, 0.94); border: 2px solid rgba(87, 215, 255, 0.4);
        border-radius: 8px; padding: 0.55rem 0.9rem; margin: 0.4rem 0 0.2rem;
        color: rgba(255, 255, 255, 0.55); font-size: 1.02rem; }
    .fn-transition { margin: 0.7rem 0; padding: 0.9rem 1.1rem; text-align: center;
        background-color: rgba(30, 30, 36, 0.92); color: #f5f5f5; border-radius: 10px;
        font-size: 1.18rem; font-weight: 800; line-height: 1.7; }
    .fn-transition .fn-tr-sub { display: block; font-size: 1.02rem; font-weight: 600; color: #cfcfcf; }
    /* ---- v7: シナリオ1（写真）Instagram風スマホ画面 ---- */
    .ig-phone {
        max-width: 400px; margin: 0.6rem auto; background-color: #ffffff; color: #111111;
        border: 3px solid #1f2430; border-radius: 34px; overflow: hidden;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28);
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .ig-status {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.5rem 1.15rem 0.15rem; font-size: 0.92rem; font-weight: 700;
    }
    .ig-status-icons { display: inline-flex; gap: 0.45rem; align-items: center; font-size: 0.85rem; }
    .ig-topbar {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.3rem 0.95rem 0.45rem; border-bottom: 1px solid #e6e6e6;
    }
    .ig-logo { font-family: "Segoe Script", "Brush Script MT", cursive; font-size: 1.45rem; font-weight: 700; }
    .ig-top-icons { display: inline-flex; gap: 0.95rem; align-items: center; flex: 0 0 auto; }
    .ig-icon { width: 25px; height: 25px; display: inline-block; vertical-align: middle; }
    .ig-profile { display: flex; align-items: center; gap: 0.65rem; padding: 0.55rem 0.9rem; }
    .ig-avatar {
        flex: 0 0 auto; width: 42px; height: 42px; border-radius: 50%;
        background: linear-gradient(45deg, #feda75, #fa7e1e, #d62976, #962fbf, #4f5bd5);
        display: flex; align-items: center; justify-content: center;
    }
    .ig-avatar > span {
        width: 36px; height: 36px; border-radius: 50%; background-color: #ffffff;
        display: flex; align-items: center; justify-content: center; font-size: 1.25rem;
    }
    .ig-avatar.sm { width: 36px; height: 36px; }
    .ig-avatar.sm > span { width: 30px; height: 30px; font-size: 1.05rem; }
    .ig-avatar.plain { background: #d9d9d9; }
    .ig-username { font-weight: 700; font-size: 1.02rem; line-height: 1.25; }
    .ig-sub { font-size: 0.85rem; color: #555555; line-height: 1.3; }
    .ig-dots { margin-left: auto; font-weight: 700; letter-spacing: 0.08rem; color: #333333; }
    .ig-photo svg { display: block; width: 100%; height: auto; }
    .ig-photo img { display: block; width: 100%; height: auto; }
    .ig-icon.sm { width: 21px; height: 21px; }
    .ig-input-icons { display: inline-flex; gap: 0.7rem; align-items: center; }
    .ig-actions { display: flex; align-items: center; gap: 1.0rem; padding: 0.55rem 0.9rem 0.1rem; }
    .ig-spacer { margin-left: auto; }
    .ig-likes { padding: 0.25rem 0.9rem 0; font-weight: 700; font-size: 0.98rem; }
    .ig-draft {
        margin: 0.4rem 0.9rem 0; display: inline-block; background-color: #fff4d6; color: #7a5200;
        border: 1px solid #e8c766; border-radius: 999px; padding: 0.12rem 0.7rem;
        font-size: 0.88rem; font-weight: 700;
    }
    .ig-caption { padding: 0.3rem 0.9rem 0; font-size: 0.98rem; line-height: 1.55; }
    .ig-comments { padding: 0.35rem 0.55rem 0.15rem; }
    .ig-comment {
        display: flex; gap: 0.55rem; align-items: flex-start; padding: 0.32rem 0.4rem;
        border-radius: 10px; font-size: 0.95rem; line-height: 1.5;
    }
    .ig-comment.alert { background-color: rgba(255, 48, 64, 0.08); border: 1.5px solid rgba(255, 48, 64, 0.55); }
    .ig-comment .tm { color: #8a8a8a; font-size: 0.8rem; margin-left: 0.4rem; }
    .ig-ava {
        flex: 0 0 auto; width: 30px; height: 30px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.0rem;
    }
    .ig-ava.big { width: 50px; height: 50px; font-size: 1.55rem; }
    /* プロフィール写真アイコン（tabibito88用）：丸枠いっぱいに写真を表示 */
    .ig-ava { position: relative; overflow: hidden; }
    .ig-ava img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; }
    .ig-addcomment { display: flex; gap: 0.55rem; align-items: center; padding: 0.25rem 0.9rem 0.55rem; color: #8a8a8a; font-size: 0.92rem; }
    .ig-posttime { padding: 0.35rem 0.9rem 0.75rem; color: #8a8a8a; font-size: 0.72rem; letter-spacing: 0.02rem; }
    .ig-comment-head {
        padding: 0.55rem 0.9rem; border-bottom: 1px solid #e6e6e6;
        font-weight: 700; text-align: center; font-size: 1.0rem;
    }
    /* ---- v7: Instagram風DM画面 ---- */
    .ig-dm-head { display: flex; align-items: center; gap: 0.6rem; padding: 0.5rem 0.9rem; border-bottom: 1px solid #e6e6e6; }
    .ig-back { font-size: 1.5rem; line-height: 1; color: #333333; }
    .ig-dm-head-icons { margin-left: auto; display: inline-flex; gap: 0.9rem; font-size: 1.15rem; }
    .ig-dm-body { padding: 0.9rem 0.9rem 1.0rem; background-color: #ffffff; min-height: 110px; }
    .ig-msg-row { display: flex; gap: 0.5rem; align-items: flex-end; margin: 0.45rem 0; }
    .ig-msg {
        background-color: #efefef; color: #111111; border-radius: 18px;
        padding: 0.55rem 0.85rem; font-size: 1.0rem; line-height: 1.55; max-width: 78%;
    }
    .ig-msg.me { background: linear-gradient(45deg, #962fbf, #d62976); color: #ffffff; margin-left: auto; }
    .ig-dm-input {
        margin: 0 0.7rem 0.8rem; border: 1.5px solid #d9d9d9; border-radius: 999px;
        padding: 0.5rem 1.0rem; color: #8a8a8a; font-size: 0.95rem;
        display: flex; justify-content: space-between; align-items: center;
    }
    .ig-dm-list-head { display: flex; justify-content: space-between; align-items: center; padding: 0.45rem 0.95rem 0.15rem; }
    .ig-search {
        margin: 0.35rem 0.9rem 0.3rem; background-color: #efefef; border-radius: 10px;
        padding: 0.45rem 0.8rem; color: #8a8a8a; font-size: 0.92rem;
    }
    .ig-dm-row { display: flex; gap: 0.7rem; align-items: center; padding: 0.6rem 0.9rem 0.9rem; }
    .ig-dm-row .prev { font-size: 0.88rem; color: #8a8a8a; line-height: 1.35; }
    .ig-dm-row.unread .prev { color: #111111; font-weight: 700; }
    .ig-unread-dot { margin-left: auto; flex: 0 0 auto; width: 10px; height: 10px; border-radius: 50%; background-color: #0095f6; }
    /* ---- v8: Instagram風の追加部品（下部ナビ・時刻区切り・既読・「その後」用） ---- */
    .ig-bottomnav {
        display: flex; justify-content: space-around; align-items: center;
        padding: 0.5rem 0.6rem 0.65rem; border-top: 1px solid #e6e6e6;
    }
    .ig-bottomnav .ig-icon { width: 26px; height: 26px; }
    .ig-nav-ava {
        width: 27px; height: 27px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.0rem;
        border: 1.5px solid #111111;
    }
    .ig-time-divider { text-align: center; color: #8a8a8a; font-size: 0.8rem; margin: 0.15rem 0 0.6rem; }
    .ig-msg-time { color: #8a8a8a; font-size: 0.72rem; align-self: center; flex: 0 0 auto; }
    .ig-read { color: #8a8a8a; font-size: 0.72rem; text-align: right; margin: 0.15rem 0.2rem 0 0; }
    .ig-dm-sender { font-size: 0.78rem; color: #8a8a8a; margin: 0.35rem 0 0.15rem 2.4rem; }
    .ig-back-head {
        display: flex; align-items: center; gap: 0.8rem; padding: 0.55rem 0.9rem;
        border-bottom: 1px solid #e6e6e6; font-weight: 700; font-size: 1.02rem;
    }
    .ig-follow-row { display: flex; gap: 0.7rem; align-items: center; padding: 0.85rem 0.9rem 0.95rem; }
    .ig-follow-btns { margin-left: auto; display: inline-flex; gap: 0.5rem; flex: 0 0 auto; }
    .ig-btn-approve {
        background-color: #0095f6; color: #ffffff; font-weight: 700; border-radius: 9px;
        padding: 0.42rem 0.95rem; font-size: 0.92rem; white-space: nowrap; flex: 0 0 auto;
    }
    .ig-btn-delete {
        background-color: #efefef; color: #111111; font-weight: 700; border-radius: 9px;
        padding: 0.42rem 0.95rem; font-size: 0.92rem; white-space: nowrap; flex: 0 0 auto;
    }
    /* ---- v8: 写真シナリオの選択肢まわり（文脈に合わせた入力欄風バー） ---- */
    .ig-choicebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #ffffff; color: #111111;
        border: 1.5px solid #d9d9d9; border-radius: 999px; padding: 0.5rem 1.0rem;
        font-size: 0.95rem; display: flex; justify-content: space-between; align-items: center;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .ig-choicebar .ph { color: #8a8a8a; display: inline-flex; align-items: center; gap: 0.55rem; }
    .ig-sharebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #ffffff; color: #111111;
        border: 1.5px solid #e0e0e0; border-radius: 14px; padding: 0.55rem 1.0rem;
        font-size: 0.98rem; display: flex; justify-content: space-between; align-items: center;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .ig-sharebar .share { color: #0095f6; font-weight: 700; }
    /* ---- v9: シナリオ2（鍵垢）X風スマホ画面 ---- */
    .x-phone {
        position: relative; max-width: 400px; margin: 0.6rem auto; background-color: #ffffff; color: #0f1419;
        border: 3px solid #0f1419; border-radius: 30px; overflow: hidden;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28);
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .x-status {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.5rem 1.15rem 0.15rem; font-size: 0.92rem; font-weight: 700;
    }
    .x-status-icons { display: inline-flex; gap: 0.45rem; align-items: center; font-size: 0.85rem; }
    .x-topbar { display: flex; align-items: center; padding: 0.35rem 0.95rem 0.4rem; }
    .x-logo { flex: 1; text-align: center; font-size: 1.55rem; font-weight: 900; line-height: 1; }
    .x-top-ava {
        width: 32px; height: 32px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.05rem; flex: 0 0 auto;
    }
    .x-top-side { width: 32px; display: inline-flex; justify-content: flex-end; align-items: center; flex: 0 0 auto; }
    .x-icon { width: 21px; height: 21px; display: inline-block; vertical-align: middle; }
    .x-tabs { display: flex; border-bottom: 1px solid #eff3f4; }
    .x-tab {
        flex: 1; text-align: center; padding: 0.65rem 0 0.55rem; color: #536471;
        font-size: 0.95rem; font-weight: 500; border-bottom: 4px solid transparent;
    }
    .x-tab.active { color: #0f1419; font-weight: 800; border-bottom-color: #1d9bf0; }
    .x-detail-head { display: flex; align-items: center; gap: 0.9rem; padding: 0.5rem 0.95rem 0.55rem; }
    .x-detail-head > div { flex: 1; min-width: 0; }
    .x-detail-title { font-weight: 800; font-size: 1.08rem; line-height: 1.3; }
    .x-detail-title .x-lock { vertical-align: -2px; margin-left: 0.15rem; }
    .x-detail-sub { color: #536471; font-size: 0.82rem; line-height: 1.3; }
    .x-back { font-size: 1.35rem; line-height: 1; color: #0f1419; }
    .x-post { display: flex; gap: 0.6rem; padding: 0.7rem 0.9rem 0.55rem; border-bottom: 1px solid #eff3f4; }
    .x-post.alert { background-color: rgba(244, 33, 46, 0.05); }
    .x-ava {
        flex: 0 0 auto; width: 42px; height: 42px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.3rem;
    }
    .x-ava.sm { width: 34px; height: 34px; font-size: 1.05rem; }
    .x-ava.big { width: 62px; height: 62px; font-size: 1.9rem; border: 3.5px solid #ffffff; }
    .x-post-main { flex: 1; min-width: 0; }
    .x-name-row { display: flex; align-items: center; gap: 0.3rem; font-size: 0.95rem; flex-wrap: wrap; }
    .x-name { font-weight: 800; color: #0f1419; }
    .x-lock { width: 15px; height: 15px; flex: 0 0 auto; }
    .x-handle { color: #536471; font-size: 0.9rem; }
    .x-dots { margin-left: auto; color: #536471; font-weight: 700; letter-spacing: 0.05rem; }
    .x-body { font-size: 0.99rem; line-height: 1.55; white-space: pre-wrap; overflow-wrap: break-word; margin-top: 0.1rem; }
    .x-body.big { font-size: 1.12rem; line-height: 1.65; }
    .x-post-time { color: #536471; font-size: 0.85rem; margin-top: 0.45rem; padding-bottom: 0.45rem; border-bottom: 1px solid #eff3f4; }
    .x-actions { display: flex; justify-content: space-between; max-width: 350px; margin-top: 0.4rem; padding-bottom: 0.15rem; }
    .x-act { display: inline-flex; align-items: center; gap: 0.28rem; color: #536471; font-size: 0.84rem; white-space: nowrap; }
    .x-act .x-icon { width: 19px; height: 19px; }
    .x-act.on-rt { color: #00ba7c; font-weight: 700; }
    .x-act.on-like { color: #f91880; font-weight: 700; }
    .x-act-set { display: inline-flex; gap: 0.8rem; color: #536471; }
    .x-quote { border: 1.5px solid #cfd9de; border-radius: 14px; padding: 0.55rem 0.7rem 0.6rem; margin-top: 0.5rem; }
    .x-shot {
        border: 1.5px solid #cfd9de; border-radius: 14px; background-color: #f7f9f9;
        padding: 0.55rem 0.7rem 0.65rem; margin-top: 0.5rem;
    }
    .x-shot-label { font-size: 0.8rem; font-weight: 700; color: #536471; margin-bottom: 0.35rem; }
    .x-shot-cap { font-size: 0.85rem; color: #536471; line-height: 1.5; margin-top: 0.4rem; }
    .x-fab {
        position: absolute; right: 14px; bottom: 66px; width: 54px; height: 54px; border-radius: 50%;
        background-color: #1d9bf0; display: flex; align-items: center; justify-content: center;
        box-shadow: 0 4px 14px rgba(29, 155, 240, 0.5);
    }
    .x-fab .x-icon { width: 26px; height: 26px; }
    .x-bottomnav {
        display: flex; justify-content: space-around; align-items: center;
        padding: 0.55rem 0.6rem 0.65rem; border-top: 1px solid #eff3f4; background-color: #ffffff;
    }
    .x-bottomnav .x-icon { width: 25px; height: 25px; }
    .x-nav-item { position: relative; display: inline-flex; }
    .x-nav-badge {
        position: absolute; top: -5px; right: -8px; background-color: #1d9bf0; color: #ffffff;
        font-size: 0.62rem; font-weight: 800; border-radius: 999px; padding: 0.05rem 0.32rem; line-height: 1.3;
    }
    /* ---- v9: X風プロフィール（鍵付きアカウント） ---- */
    .x-cover { height: 72px; background: linear-gradient(120deg, #4c1d95, #7c3aed 55%, #1d9bf0); }
    .x-profile-body { padding: 0 0.95rem 0.6rem; }
    .x-profile-top { display: flex; justify-content: space-between; align-items: flex-end; margin-top: -24px; }
    .x-followbtn {
        background-color: #0f1419; color: #ffffff; font-weight: 800; font-size: 0.85rem;
        border-radius: 999px; padding: 0.38rem 0.95rem;
    }
    .x-profile-name { font-weight: 800; font-size: 1.18rem; margin-top: 0.35rem; display: flex; align-items: center; gap: 0.3rem; }
    .x-profile-handle { color: #536471; font-size: 0.92rem; }
    .x-locknote {
        display: flex; gap: 0.6rem; background-color: #f7f9f9; border-radius: 12px;
        padding: 0.6rem 0.75rem; margin-top: 0.6rem; font-size: 0.9rem; line-height: 1.5;
    }
    .x-locknote .ttl { font-weight: 800; }
    .x-counts { display: flex; gap: 1.1rem; margin-top: 0.6rem; font-size: 0.92rem; color: #536471; }
    .x-counts b { color: #0f1419; }
    .x-follower-list { padding: 0.55rem 0.95rem 0.75rem; font-size: 0.9rem; color: #536471; line-height: 1.6; border-top: 1px solid #eff3f4; }
    .x-follower-list .ttl { color: #0f1419; font-weight: 800; font-size: 0.92rem; }
    /* ---- v9: X風DM画面・メッセージ一覧 ---- */
    .x-dm-body { padding: 0.85rem 0.9rem 0.95rem; min-height: 110px; }
    .x-dm-body .x-shot { margin-top: 0.6rem; }
    .x-msg-row { display: flex; gap: 0.5rem; align-items: flex-end; margin: 0.45rem 0; }
    .x-msg {
        background-color: #eff3f4; color: #0f1419; border-radius: 20px 20px 20px 6px;
        padding: 0.55rem 0.85rem; font-size: 0.99rem; line-height: 1.55; max-width: 78%;
    }
    .x-msg.me { background-color: #1d9bf0; color: #ffffff; border-radius: 20px 20px 6px 20px; margin-left: auto; }
    .x-msg-time { color: #536471; font-size: 0.72rem; text-align: center; margin: 0.4rem 0 0.2rem; }
    .x-dm-input {
        margin: 0 0.7rem 0.8rem; background-color: #eff3f4; border-radius: 999px;
        padding: 0.52rem 1.0rem; color: #536471; font-size: 0.95rem;
        display: flex; justify-content: space-between; align-items: center;
    }
    .x-dm-list-row { display: flex; gap: 0.65rem; align-items: flex-start; padding: 0.65rem 0.9rem; border-bottom: 1px solid #eff3f4; }
    .x-dm-list-row > div { flex: 1; min-width: 0; }
    .x-dm-list-row .prev { font-size: 0.88rem; color: #536471; line-height: 1.45; }
    .x-dm-list-row.unread .prev { color: #0f1419; font-weight: 700; }
    .x-dm-list-row .tm { margin-left: auto; color: #536471; font-size: 0.8rem; flex: 0 0 auto; }
    .x-unread-dot { flex: 0 0 auto; width: 9px; height: 9px; border-radius: 50%; background-color: #1d9bf0; margin-top: 0.4rem; }
    /* ---- v9: 鍵垢シナリオの選択肢まわり（入力欄風バー） ---- */
    .x-composebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #ffffff; color: #0f1419;
        border: 1.5px solid #e3e8ea; border-radius: 16px; padding: 0.6rem 0.95rem;
        display: flex; align-items: center; gap: 0.6rem;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .x-composebar .ph { color: #536471; font-size: 1.0rem; flex: 1; }
    .x-postbtn {
        background-color: #1d9bf0; color: #ffffff; font-weight: 800; font-size: 0.9rem;
        border-radius: 999px; padding: 0.4rem 1.0rem; opacity: 0.55; white-space: nowrap;
    }
    .x-choicebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #eff3f4; color: #536471;
        border-radius: 999px; padding: 0.52rem 1.0rem; font-size: 0.95rem;
        display: flex; justify-content: space-between; align-items: center;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    /* ---- v14: 滑らかなアニメーション（短く、操作をブロックしない） ---- */
    @keyframes simFadeIn { from { opacity: 0; } to { opacity: 1; } }
    @keyframes simRiseIn {
        from { opacity: 0; transform: translateY(10px); }
        to { opacity: 1; transform: none; }
    }
    @keyframes simPop {
        0% { transform: scale(1); }
        40% { transform: scale(1.3); }
        100% { transform: scale(1); }
    }
    @keyframes fnTypingBlink { 0%, 100% { opacity: 0.45; } 50% { opacity: 1; } }
    /* 場面の切り替わりは、枠全体がふわっと現れる */
    .ig-phone, .x-phone, .fn-frame { animation: simFadeIn 0.25s ease both; }
    /* コメント・ポスト・DMは下からふわっと現れる */
    .ig-comment, .ig-msg-row, .x-post, .x-msg-row, .x-dm-list-row {
        animation: simRiseIn 0.3s ease both;
    }
    /* ゲーム：新しい発言だけが現れる（ログ全体は毎回動かさない） */
    .fn-msg.new { animation: simRiseIn 0.3s ease both; }
    .fn-stamp { animation: simPop 0.3s ease both; }
    /* 「入力中…」は静かに明滅させ、メッセージ出現につなげる */
    .fn-typing { animation: fnTypingBlink 1.1s ease-in-out infinite; }
    /* いいね・リポスト済みアイコンの小さなポップ */
    .x-act.on-like .x-icon, .x-act.on-rt .x-icon { animation: simPop 0.35s ease both; }
    @media (prefers-reduced-motion: reduce) {
        .ig-phone, .x-phone, .fn-frame, .ig-comment, .ig-msg-row,
        .x-post, .x-msg-row, .x-dm-list-row, .fn-msg.new, .fn-stamp,
        .fn-typing, .x-act.on-like .x-icon, .x-act.on-rt .x-icon {
            animation: none !important;
        }
    }
    /* ---- v14: X風Web版レイアウト（広い幅のときだけ3カラムにする） ---- */
    /* 狭い幅ではラッパーは display:contents で、従来のスマホ版のまま */
    .x-web { display: contents; }
    .x-nav, .x-aside { display: none; }
    .x-nav-item {
        display: flex; align-items: center; gap: 1.0rem;
        padding: 0.6rem 0.8rem; border-radius: 999px; font-size: 1.12rem; color: #0f1419;
    }
    .x-nav-item.active { font-weight: 800; }
    .x-nav-logo { font-size: 1.8rem; font-weight: 900; padding: 0.3rem 0.8rem 0.7rem; }
    .x-nav-postbtn {
        margin-top: 0.7rem; background-color: #1d9bf0; color: #ffffff; text-align: center;
        font-weight: 800; font-size: 1.05rem; border-radius: 999px; padding: 0.75rem 0;
        box-shadow: 0 4px 14px rgba(29, 155, 240, 0.4);
    }
    .x-nav-profile { margin-top: auto; display: flex; align-items: center; gap: 0.6rem; padding: 0.6rem 0.8rem; }
    .x-nav-profile .who { line-height: 1.3; }
    .x-nav-profile .who .nm { font-weight: 800; font-size: 0.95rem; }
    .x-nav-profile .who .hd { color: #536471; font-size: 0.85rem; }
    .x-aside-search {
        background-color: #eff3f4; border-radius: 999px; padding: 0.6rem 1.1rem;
        color: #536471; font-size: 0.95rem; margin-bottom: 0.9rem;
        display: flex; align-items: center; gap: 0.5rem;
    }
    .x-aside-box { background-color: #f7f9f9; border-radius: 16px; padding: 0.8rem 1.0rem; margin-bottom: 0.9rem; }
    .x-aside-title { font-weight: 800; font-size: 1.12rem; margin-bottom: 0.55rem; }
    .x-aside-trend { padding: 0.4rem 0; }
    .x-aside-trend .cat { color: #536471; font-size: 0.8rem; }
    .x-aside-trend .kw { font-weight: 800; font-size: 0.97rem; }
    .x-aside-trend .cnt { color: #536471; font-size: 0.8rem; }
    .x-aside-user { display: flex; align-items: center; gap: 0.6rem; padding: 0.4rem 0; }
    .x-aside-user .who { line-height: 1.3; }
    .x-aside-user .who .nm { font-weight: 800; font-size: 0.93rem; }
    .x-aside-user .who .hd { color: #536471; font-size: 0.85rem; }
    .x-aside-followbtn {
        margin-left: auto; background-color: #0f1419; color: #ffffff; font-weight: 800;
        font-size: 0.83rem; border-radius: 999px; padding: 0.34rem 0.9rem; flex: 0 0 auto;
    }
    .x-aside-foot { color: #536471; font-size: 0.75rem; line-height: 1.7; padding: 0 0.4rem; }
    @media (min-width: 1000px) {
        .x-web { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
        .x-nav {
            display: flex; flex-direction: column; flex: 0 0 250px;
            padding: 0.7rem 0.9rem 1rem; position: sticky; top: 0; height: 100dvh;
        }
        .x-web .x-phone {
            flex: 0 1 600px; max-width: 600px; margin: 0;
            border: none; border-radius: 0; box-shadow: none;
            border-left: 1px solid #eff3f4; border-right: 1px solid #eff3f4;
        }
        /* Web版には無いスマホ用部品は隠す */
        .x-web .x-status, .x-web .x-bottomnav, .x-web .x-fab { display: none; }
    }
    @media (min-width: 1000px) and (max-width: 1279px) {
        /* 中間の幅ではナビをアイコンだけの細い列にする（実物と同じ段階変化） */
        .x-nav { flex-basis: 84px; align-items: center; padding: 0.7rem 0.4rem 1rem; }
        .x-nav-item { padding: 0.6rem; }
        .x-nav-item .x-nav-label, .x-nav-profile .who { display: none; }
        .x-nav-postbtn { font-size: 0; width: 50px; height: 50px; border-radius: 50%; padding: 0; }
        .x-nav-postbtn::after { content: "＋"; font-size: 1.4rem; line-height: 50px; }
    }
    @media (min-width: 1120px) {
        .x-aside { display: block; flex: 0 0 330px; padding: 0.7rem 1.1rem; position: sticky; top: 0; }
    }
    /* ---- v15: 解説など狭いコンテナ内でのX Web版レイアウト ----
       解説画面では表示コンテナが約700pxしかないのに、ビューポート基準の
       メディアクエリで3カラムが発動し、タイムライン列が押しつぶされて
       いた。そのため解説側では専用クラス x-web-compact を使い、
       ビューポート幅によらず「アイコンのみの細いナビ列＋タイムライン列」
       の2列に固定する（右サイドバーは出さない）。 */
    .x-web-compact { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
    .x-web-compact .x-nav {
        display: flex; flex-direction: column; flex: 0 0 84px; align-items: center;
        padding: 0.7rem 0.4rem 1rem; background-color: #ffffff;
        position: static; height: auto;
    }
    .x-web-compact .x-nav-item { padding: 0.6rem; }
    .x-web-compact .x-nav-item .x-nav-label, .x-web-compact .x-nav-profile .who { display: none; }
    .x-web-compact .x-nav-postbtn { font-size: 0; width: 50px; height: 50px; border-radius: 50%; padding: 0; }
    .x-web-compact .x-nav-postbtn::after { content: "＋"; font-size: 1.4rem; line-height: 50px; }
    .x-web-compact .x-aside { display: none; }
    .x-web-compact .x-phone {
        flex: 0 1 600px; max-width: 600px; margin: 0;
        border: none; border-radius: 0; box-shadow: none;
        border-left: 1px solid #eff3f4; border-right: 1px solid #eff3f4;
    }
    .x-web-compact .x-status, .x-web-compact .x-bottomnav, .x-web-compact .x-fab { display: none; }
    /* ---- v14: Instagram風Web版レイアウト（従来描画フォールバック／解説の再現用） ---- */
    .igw { display: contents; }
    .igw-nav, .igw-aside { display: none; }
    .igw-logo {
        font-family: "Segoe Script", "Brush Script MT", cursive;
        font-size: 1.5rem; font-weight: 700; padding: 0.4rem 0.7rem 1.1rem;
    }
    .igw-navitem {
        display: flex; align-items: center; gap: 0.9rem;
        padding: 0.62rem 0.7rem; border-radius: 9px; font-size: 1.0rem; color: #111111;
    }
    .igw-navitem.active { font-weight: 800; }
    .igw-profile { display: flex; align-items: center; gap: 0.7rem; padding: 0.2rem 0.2rem 1.0rem; }
    .igw-sug-head {
        display: flex; justify-content: space-between; align-items: center;
        color: #8a8a8a; font-weight: 700; font-size: 0.9rem; margin-bottom: 0.5rem;
    }
    .igw-sug-head span:last-child { color: #111111; font-size: 0.8rem; }
    .igw-sug { display: flex; align-items: center; gap: 0.65rem; padding: 0.32rem 0; }
    .igw-sug .who { line-height: 1.3; }
    .igw-sug .who b { font-size: 0.92rem; }
    .igw-sug .who div { font-size: 0.8rem; color: #8a8a8a; }
    .igw-sug .follow { margin-left: auto; color: #0095f6; font-size: 0.82rem; font-weight: 700; flex: 0 0 auto; }
    .igw-foot { margin-top: 1.4rem; font-size: 0.72rem; color: #c7c7c7; line-height: 1.7; }
    @media (min-width: 1024px) {
        .igw { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
        .igw-nav {
            display: flex; flex-direction: column; flex: 0 0 245px;
            border-right: 1px solid #dbdbdb; padding: 1.5rem 0.75rem 1rem;
            position: sticky; top: 0; height: 100dvh; background-color: #ffffff;
        }
        .igw .ig-phone {
            flex: 0 1 630px; max-width: 630px; margin: 0;
            border: none; border-radius: 0; box-shadow: none;
            border-left: 1px solid #dbdbdb; border-right: 1px solid #dbdbdb;
        }
        .igw .ig-status, .igw .ig-bottomnav { display: none; }
    }
    @media (min-width: 1280px) {
        .igw-aside { display: block; flex: 0 0 320px; padding: 2.0rem 1.1rem; position: sticky; top: 0; }
    }
    /* ---- v15: 解説など狭いコンテナ内でのInstagram Web版レイアウト ----
       解説画面では表示コンテナが約700pxしかないのに、ビューポート基準の
       メディアクエリで3列レイアウトが発動し、フィード列が押しつぶされて
       いた。そのため解説側では専用クラス igw-compact を使い、ビューポート
       幅によらず「アイコンのみの細いナビ列＋フィード列」の2列に固定する
       （右おすすめ列は出さない）。プレイ画面（全幅）の3列表示は従来どおり。 */
    .igw-compact { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
    .igw-compact .igw-nav {
        display: flex; flex-direction: column; align-items: center;
        flex: 0 0 72px; padding: 1.2rem 0.3rem 1rem;
        border-right: 1px solid #dbdbdb; background-color: #ffffff;
        position: static; height: auto;
    }
    .igw-compact .igw-logo { display: none; }
    .igw-compact .igw-navitem { padding: 0.62rem; gap: 0; }
    .igw-compact .igw-navitem > span:last-child { display: none; }
    .igw-compact .igw-aside { display: none; }
    .igw-compact .ig-phone {
        flex: 0 1 630px; max-width: 630px; margin: 0;
        border: none; border-radius: 0; box-shadow: none;
        border-right: 1px solid #dbdbdb;
    }
    .igw-compact .ig-status, .igw-compact .ig-bottomnav { display: none; }
    /* ---- v14: ゲーム画面の狭い幅向けコンパクト配置 ---- */
    @media (max-width: 640px) {
        .fn-topbar { padding: 0.45rem 0.6rem; gap: 0.4rem; }
        .fn-player { font-size: 0.98rem; gap: 0.4rem; }
        .fn-ava { width: 1.9rem; height: 1.9rem; font-size: 1.05rem; }
        .fn-chip { font-size: 0.82rem; padding: 0.1rem 0.45rem; }
        .fn-party { padding: 0.5rem 0.6rem 0.05rem; gap: 0.4rem; }
        .fn-member { flex: 1 1 7.2rem; padding: 0.35rem 0.5rem; }
        .fn-member .fn-mname { font-size: 0.92rem; }
        .fn-playrow { padding: 0.45rem 0.6rem 0.15rem; }
        .fn-playbtn { font-size: 1.08rem; padding: 0.4rem 0; }
        .fn-modebar { padding: 0.5rem 0.6rem 0; gap: 0.4rem; }
        .fn-mode { font-size: 0.9rem; }
        .fn-chat { margin: 0.5rem 0.6rem 0.6rem; padding: 0.55rem 0.6rem 0.6rem; }
        .fn-msg .fn-bub { max-width: 92%; font-size: 0.99rem; padding: 0.36rem 0.6rem; }
        .fn-input { margin: 0 0.6rem 0.6rem; padding: 0.42rem 0.6rem; font-size: 0.92rem; }
        .fn-transition { font-size: 1.05rem; padding: 0.7rem 0.8rem; }
    }
    /* ---- v14: 解説の冒頭で後から明かす「実は…」の導入 ---- */
    .exp-intro {
        border: 2px solid #d9d9d9; border-radius: 14px; background-color: #fffdf5;
        padding: 0.9rem 1.05rem; margin: 0.4rem 0 0.6rem;
        font-size: 1.02rem; line-height: 1.65;
    }
    .exp-intro-head { font-weight: 800; font-size: 1.2rem; margin-bottom: 0.35rem; }
    .exp-intro-did { margin-top: 0.55rem; font-weight: 700; }
    .exp-intro-item { margin-left: 0.4rem; }
    .exp-intro-foot { margin-top: 0.55rem; color: #555555; }
    .exp-intro.ig { border-color: #e1306c; background-color: rgba(225, 48, 108, 0.05); }
    .exp-intro.x { border-color: #1d9bf0; background-color: rgba(29, 155, 240, 0.05); }
    .exp-intro.fn {
        background-color: rgba(13, 10, 34, 0.94); color: #eaf6ff;
        border-color: #37c8f5; border-radius: 6px;
    }
    .exp-intro.fn .exp-intro-foot { color: #9be7ff; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------- セッション状態の初期化 ----------
ss = st.session_state
ss.setdefault("screen", "id")        # id / select / play / ending / aftermath / explain
ss.setdefault("user_id", "")
ss.setdefault("scenario", None)
ss.setdefault("node", "start")
ss.setdefault("attempt", 1)
ss.setdefault("info_count", 0)
ss.setdefault("info_items", [])      # 渡してしまった個人情報の名前（シナリオ3の解説用）
ss.setdefault("history", [])         # [(場面, 選択肢), ...]
ss.setdefault("node_path", [])       # 遷移してきた場面IDのスタック（「一つ前に戻る」用・記録には影響しない）
ss.setdefault("outcome", None)       # "trap" / "safe" / "caution"
ss.setdefault("ending_text", "")
ss.setdefault("ending_node", None)   # 到達した結末場面のID（結末画面の演出用）
ss.setdefault("aftermath_step", 0)   # 「その後」場面の表示位置（v6・演出専用、記録には影響しない）


def start_scenario(scenario_id):
    """シナリオを開始する（試行回数は完了回数+1で決める）。"""
    ss.scenario = scenario_id
    ss.node = "start"
    ss.attempt = count_finished_attempts(ss.user_id, scenario_id) + 1
    ss.info_count = 0
    ss.info_items = []
    ss.history = []
    ss.node_path = []
    ss.outcome = None
    ss.ending_text = ""
    ss.ending_node = None
    ss.aftermath_step = 0
    ss.screen = "play"


def reset_run_state():
    """進行中のシナリオの状態をリセットする（画面移動用。ログは残る）。"""
    ss.scenario = None
    ss.node = "start"
    ss.attempt = 1
    ss.info_count = 0
    ss.info_items = []
    ss.history = []
    ss.node_path = []
    ss.outcome = None
    ss.ending_text = ""
    ss.ending_node = None
    ss.aftermath_step = 0


def finish_run(outcome, ending_text, outcome_label):
    """結末に到達したときの処理（結末行をログに記録する）。"""
    append_log(ss.user_id, ss.scenario, "結末", outcome_label,
               "はい" if outcome == "trap" else "いいえ", ss.attempt)
    ss.outcome = outcome
    ss.ending_text = ending_text
    ss.screen = "ending"


def choose(choice):
    """選択肢ボタンが押されたときの処理。"""
    sc = SCENARIOS[ss.scenario]
    node = sc["nodes"][ss.node]
    # 選択そのものをログに記録
    append_log(ss.user_id, ss.scenario, node["stage"], choice["label"],
               "はい" if choice.get("risk") == "danger" else "いいえ", ss.attempt)
    ss.history.append((node["stage"], choice["label"]))
    if choice.get("info"):
        ss.info_count += 1
        ss.info_items.append(choice.get("info_item", "個人情報"))

    ss.ending_node = choice["next"]
    nxt = sc["nodes"][choice["next"]]
    if nxt.get("dynamic_ending"):
        # シナリオ3：答えた個人情報の数で結末が決まる
        if ss.info_count >= 2:
            finish_run(
                "trap",
                "数日後の夕方。学校の帰り道、川沿いの道を歩いていると、"
                "知らない大人に声をかけられました。\n\n"
                "「タロウだよ。ゲームの。いつもこの道を通るんだね」\n\n"
                "タロウは、あなたが答えた学校・町・駅・帰り道を組み合わせて、"
                "待つ場所と時間を当ててしまったのです。\n\n"
                "怖くなって、近くのコンビニにかけこんで、家の人に電話しました…。",
                "罠にかかった（情報を組み合わせて特定された）",
            )
        elif ss.info_count == 1:
            finish_run(
                "caution",
                "1つだけ答えてしまいました。タロウは「もっと知りたいな」と"
                "言っていましたが、今回はそれ以上は分からなかったようです。\n\n"
                "でも、情報は集まると組み合わされてしまいます。"
                "あと1つ答えていたら、危なかったかもしれません…。",
                "回避できた（1つだけ答えた）",
            )
        else:
            finish_run(
                "safe",
                "大事な情報は1つも答えませんでした。タロウは、それ以上聞いてきませんでした。セーフ！",
                "回避できた",
            )
    elif "ending" in nxt:
        outcome_label = {
            "trap": "罠にかかった",
            "caution": "間一髪で回避できた",
            "safe": "回避できた",
        }[nxt["ending"]]
        finish_run(nxt["ending"], nxt["text"], outcome_label)
    else:
        # 「一つ前に戻る」用に、遷移元の場面を積んでおく（ログには影響しない）
        ss.node_path.append(ss.node)
        ss.node = choice["next"]
    st.rerun()

def go_back_one_scene():
    """一つ前の場面に戻る（プレイ中のみ・最初の場面では戻れない）。

    ログは一切書かない・消さない・上書きしない。直前の選択を
    ss.history から取り除いて場面を巻き戻すだけなので、選び直した
    選択は通常の choose() であらためてログに追記され、最初の選択の
    行も選び直しの行も、両方ログに残る。
    ゲームシナリオで個人情報を答えていた場合は、その分も巻き戻す。
    """
    if ss.screen != "play" or not ss.node_path:
        return
    prev_node = ss.node_path.pop()
    if ss.history:
        stage, label = ss.history.pop()
        _n, c = find_choice(ss.scenario, stage, label)
        if c is not None and c.get("info"):
            ss.info_count = max(0, ss.info_count - 1)
            item = c.get("info_item", "個人情報")
            for i in range(len(ss.info_items) - 1, -1, -1):
                if ss.info_items[i] == item:
                    del ss.info_items[i]
                    break
    ss.node = prev_node
    ss.ending_node = None
    st.rerun()


def find_choice(scenario_id, stage, label):
    """(場面ラベル, 選択肢ラベル) から、場面と選択肢の定義を探す（解説用）。"""
    for n in SCENARIOS[scenario_id]["nodes"].values():
        if n.get("stage") == stage:
            for c in n.get("choices", []):
                if c["label"] == label:
                    return n, c
    return None, None


def applied_turning_points():
    """この挑戦で実際に通った「分かれ目」の一覧を返す（解説用）。"""
    tps = []
    if ss.scenario == "game":
        # シナリオ3：個人情報を答えた場面が、そのまま分かれ目
        for stage, label in ss.history:
            n, c = find_choice("game", stage, label)
            if c is not None and c.get("info"):
                tps.append({
                    "title": f"{n.get('topic', '個人情報')}を答えた場面",
                    "what": (
                        f"「{c.get('info_item', '個人情報')}」を答えました。"
                        "その場では小さな情報でも、集まると組み合わさってしまいます。"
                    ),
                    "better": n.get("better", ""),
                    "alt": n.get("alt", ""),
                })
    else:
        hist_labels = [label for _, label in ss.history]
        for tp in SCENARIOS[ss.scenario].get("turning_points", []):
            if any(label in hist_labels for label in tp["labels"]):
                tps.append(tp)
    return tps


def is_turning_point(stage, label):
    """その選択が「分かれ目」だったかどうか（履歴再生の印用）。"""
    if ss.scenario == "game":
        _, c = find_choice("game", stage, label)
        return c is not None and bool(c.get("info"))
    for tp in SCENARIOS[ss.scenario].get("turning_points", []):
        if label in tp["labels"]:
            return True
    return False


# ============================================================
# v4：解説画面のビジュアル部品
# ============================================================
def danger_percent():
    """危険度ゲージの値（0〜100）。結果と、渡した情報の数から決める。"""
    if ss.scenario == "game":
        return {0: 10, 1: 55}.get(ss.info_count, 100)
    return {"trap": 100, "caution": 65, "safe": 20}.get(ss.outcome, 20)


def danger_label(pct):
    if pct >= 80:
        return "とても高い"
    if pct >= 50:
        return "高い"
    return "低め"


def render_timeline():
    """選択履歴をタイムラインで再現する（分かれ目に★、最後に結末と危険度）。"""
    items = []
    for i, (stage, label) in enumerate(ss.history, start=1):
        star = is_turning_point(stage, label)
        cls = "tl-item star" if star else "tl-item"
        dot = "★" if star else str(i)
        badge = '<div class="tl-badge">★ ここが分かれ目</div>' if star else ""
        items.append(
            f'<div class="{cls}"><div class="tl-dot">{dot}</div>'
            f'<div class="tl-card"><div class="tl-stage">{_html.escape(stage)}</div>'
            f'<div class="tl-choice">{_html.escape(label)}</div>{badge}</div></div>'
        )
    end_label = outcome_display_label(ss.outcome)
    items.append(
        '<div class="tl-item end"><div class="tl-dot">🏁</div>'
        '<div class="tl-card"><div class="tl-stage">結末</div>'
        f'<div class="tl-choice">{end_label}</div></div></div>'
    )
    st.markdown(f'<div class="tl">{"".join(items)}</div>', unsafe_allow_html=True)
    pct = danger_percent()
    color = "#dc2626" if pct >= 80 else ("#d97706" if pct >= 50 else "#128a5c")
    st.markdown(
        f"**危険度： {danger_label(pct)}**"
        f'<div class="gauge-track"><div class="gauge-fill" '
        f'style="width:{pct}%;background-color:{color}"></div></div>',
        unsafe_allow_html=True,
    )


GAME_INFO_TOPICS = ["学校の名前", "住んでいる町", "最寄り駅", "部活と帰り道"]


def render_game_combo():
    """シナリオ3：集まった情報がどう組み合わさるかの図解。"""
    got_names = [item.split("（")[0] for item in ss.info_items]
    chips = []
    for i, topic in enumerate(GAME_INFO_TOPICS):
        if i:
            chips.append('<span class="combo-plus">＋</span>')
        if topic in got_names:
            chips.append(f'<span class="chip got">✅ {topic}</span>')
        else:
            chips.append(f'<span class="chip safe">{topic}（答えていない）</span>')
    st.markdown(f'<div class="combo">{"".join(chips)}</div>', unsafe_allow_html=True)
    st.markdown("⬇ **組み合わさると…**")
    if ss.info_count >= 2:
        result = "学校も、通学の様子も、ほぼ特定できる状態になってしまいました"
        cls = "combo-result"
    elif ss.info_count == 1:
        result = ("まだ特定はされませんでした。でも、あと1つ集まると、"
                  "組み合わさってしまうところでした")
        cls = "combo-result"
    else:
        result = "タロウには何も分かりませんでした。その慎重さが、あなたを守りました"
        cls = "combo-result ok"
    st.markdown(f'<div class="{cls}">{result}</div>', unsafe_allow_html=True)


def render_photo_combo():
    """シナリオ1：写真の背景＋返信が組み合わさる図解（罠・間一髪のときだけ）。"""
    if ss.ending_node == "end_trap":
        reply_chip = "返信「うん、家からバスですぐだよ」"
        result = "遊びに行く場所と、生活している場所のあたりが、はっきり分かってしまいました"
    elif ss.ending_node == "end_caution":
        reply_chip = "返信「うん、近所だよ〜」"
        result = "ぼかしたつもりでも、生活している場所を当てられてしまいました"
    else:
        return
    st.markdown(
        '<div class="combo">'
        '<span class="chip got">📷 写真の中のカップ（わくわくランドの文字）</span>'
        '<span class="combo-plus">＋</span>'
        f'<span class="chip got">💬 {reply_chip}</span></div>'
        "⬇ **組み合わさると…**"
        f'<div class="combo-result">{result}</div>',
        unsafe_allow_html=True,
    )


# ============================================================
# v13：解説画面を「物語として追体験する」見せ方にする
# ------------------------------------------------------------
# 従来の解説は、文章（分かれ目カード＋「本当の世界だったら」の地の文）が
# 中心で、文字の壁になっていた。内容（物語・分かれ目の what／better／alt、
# real_world、要点）自体は変えず、見せ方だけを変える：
#   ・分かれ目は、その場面を各シナリオ自身のUI（Instagram風／X風／
#     フォートナイト風チャット）で再現し、短い注釈吹き出しを添える
#   ・「本当の世界だったら」は、各シナリオの画面の中で、吹き出しの
#     連なりとして読める形にする
# EXPLAIN_STORY_STYLE を False にすると、従来の文章版の解説に戻る
# （先生から指摘があった場合の切り戻し用。文章版のコードは残してある）。
# ============================================================
EXPLAIN_STORY_STYLE = True


def _exp_scene_head(tp, chosen_label):
    """分かれ目の見出し（★ ここが分かれ目＋場面名＋自分の選択）。"""
    st.markdown(
        '<div class="exp-scene-head"><span class="exp-star">★ ここが分かれ目</span>'
        f'{_html.escape(tp["title"])}'
        f'<span class="exp-chosen">あなたは「{_html.escape(chosen_label)}」を選びました</span>'
        "</div>",
        unsafe_allow_html=True,
    )


def _exp_note(kind, label, text):
    """場面に添える短い注釈吹き出し（何が危なかったか／どうすればよかったか）。"""
    cls = {"photo": "ig", "locked": "x", "game": "fn"}[ss.scenario]
    icon = "⚠️" if kind == "danger" else "✅"
    st.markdown(
        f'<div class="exp-note {cls} {kind}">'
        f'<div class="exp-note-label">{icon} {label}</div>'
        f"<div>{_html.escape(text)}</div></div>",
        unsafe_allow_html=True,
    )


def _exp_tp_notes(tp):
    """分かれ目データ（what／better／alt）を注釈吹き出し＋折りたたみで添える。"""
    _exp_note("danger", "何が危なかったか", tp["what"])
    if tp.get("better"):
        _exp_note("better", "どうすればよかったか", tp["better"])
    if tp.get("alt"):
        with st.expander("👀 別の選び方をしていたら…"):
            st.write(tp["alt"])


def _explain_photo_scene(tp):
    """写真シナリオの分かれ目場面を、Instagramの投稿画面で再現する。"""
    caption = "夏休みきたー！激アツ！！今日はみんなでわくわくランドいってきた！楽しかったー！！✨"
    if any(label in tp["labels"] for label in
           ("そのまま投稿する", "顔にスタンプをつけて投稿する")):
        # 投稿した場面：投稿が公開され、友だちのコメントがついた画面
        ig_post_screen(
            PHOTO_CLOCKS.get("posted", "17:20"), caption,
            likes=12, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！わたしが撮った写真、よく撮れてるでしょ✨", "17:20"),
                ("⚽", "riku_55", "わくわくランドだね！ぼくも夏休みに行ったよ", "17:23"),
            ],
            web=True, compact=True,
        )
    else:
        # 知らない人のコメントに答えた場面：知らない人のコメントを強調した画面
        ig_post_screen(
            PHOTO_CLOCKS.get("stranger", "17:32"), caption,
            likes=26, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！楽しそう〜✨", "17:20"),
                ("🌷", "sakura_saku", "写真うまい！", "17:25"),
                ("🕶️", "tabibito88", "すごいいい写真！✨ もしかして地元の子？バスで来たの？", "17:32", True),
            ],
            web=True, compact=True,
        )


def _explain_locked_scene(tp):
    """鍵垢シナリオの分かれ目場面を、Xの画面で再現する。"""
    if "フォロワーだけだし、愚痴を書いちゃう" in tp["labels"]:
        # イライラを書いた場面：自分のポストとフォロワーの返信スレッド
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="3", reposts="0", likes="3", locked=True, big=True,
            detail_time="22:14 · フォロワーのみ",
        )
        inner += _x_post_html("🌸", "ゆい", "yui_chan", "22:16",
                              "それはひどいね…大丈夫？")
        inner += _x_post_html("💬", "みく", "miku_chan", "22:18",
                              "何があったか、今度聞くね")
        inner += _x_post_html("⚽", "りく", "riku_55", "22:21",
                              "えっ、何があったの？大丈夫？")
        x_detail_screen(LOCKED_CLOCKS.get("written", "22:16"), "ポスト", None, inner, web=True, compact=True)
    else:
        # 流出が分かった後の場面：翌朝、みくからのDMでスクショ流出を知る
        clock = LOCKED_CLOCKS.get("morning", "翌日 07:48")
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="4", reposts="0", likes="3", locked=True,
        )
        x_home_screen(clock, inner, tabs=False, fab=False, web=True, compact=True)
        x_dm_screen(
            clock, "みく", "miku_chan", "💬",
            [("other", "ねえ…これ、あなたの投稿じゃない？スクショが、他のクラスの子の"
              "ところにも回ってるみたい💦")],
            attachment=_x_shot_html(
                "（あなたの鍵アカ投稿のスクショ。鍵マークのついた画面が、"
                "そのまま写っています）"),
            time_divider="今日 07:48",
            web=True, compact=True,
        )


def _game_tp_entries():
    """ゲームシナリオで実際に通った分かれ目を (ノードID, ノード, 選択肢, tp) で返す。

    tp の中身（title／what／better／alt）の作り方は applied_turning_points と同じ。
    """
    entries = []
    nodes = SCENARIOS["game"]["nodes"]
    by_stage = {n.get("stage"): nid for nid, n in nodes.items() if n.get("stage")}
    for stage, label in ss.history:
        n, c = find_choice("game", stage, label)
        if c is not None and c.get("info"):
            tp = {
                "title": f"{n.get('topic', '個人情報')}を答えた場面",
                "what": (
                    f"「{c.get('info_item', '個人情報')}」を答えました。"
                    "その場では小さな情報でも、集まると組み合わさってしまいます。"
                ),
                "better": n.get("better", ""),
                "alt": n.get("alt", ""),
            }
            entries.append((by_stage.get(stage), n, c, tp))
    return entries


def _explain_game_scene(node_id, node, choice):
    """ゲームシナリオの分かれ目場面を、パーティーチャットで再現する。"""
    lines = [
        _fn_other("タロウ🎮", node.get("time", ""), node.get("ask", "")),
        _fn_me(node.get("time", ""), choice.get("reply", choice["label"])),
        _fn_sys("⚠ ここが分かれ目でした"),
    ]
    st.markdown(_fn_frame("match", "".join(lines), node_id),
                unsafe_allow_html=True)


def _explain_intro(tps):
    """解説の冒頭で、結果を後から明かす「実は…」の導入（v14）。

    結末画面では判定を出さない代わりに、ここで初めて、自分がしていた
    危ない行動と、その結果どうなっていたかを告白する形で伝える。
    表示だけの変更で、outcome 判定・危険度・ログには一切触れない。
    """
    cls = {"photo": "ig", "locked": "x", "game": "fn"}[ss.scenario]
    did = []
    if ss.scenario == "game":
        did = [f"タロウに「{item.split('（')[0]}」を答えたこと"
               for item in ss.info_items]
    else:
        hist_labels = [label for _, label in ss.history]
        for tp in tps:
            chosen = next((label for label in tp["labels"] if label in hist_labels),
                          tp["labels"][0])
            did.append(f"「{tp['title']}」で『{chosen}』を選んだこと")
    if ss.outcome == "trap":
        head = "実は…あなたは、アウトでした"
        body = ("物語の中で起きたことは、偶然ではありません。"
                "あなたの選んだ行動が、そのまま結果につながったのです。")
    elif ss.outcome == "caution":
        head = "実は…間一髪でした"
        body = ("大きな被害にはなりませんでしたが、あと少しで、"
                "取り返しのつかないことになるところでした。")
    elif did:
        head = "実は…危ない場面がありました"
        body = ("途中の分かれ目には危ない場面がありましたが、"
                "あなたは上手に避けることができました。")
    else:
        head = "実は…今回の道は、最後まで安全でした"
        body = "危ない行動をせずに進めました。その慎重さが、あなたを守りました。"
    did_html = ""
    if did:
        items = "".join(
            f'<div class="exp-intro-item">・{_html.escape(d)}</div>' for d in did)
        did_html = f'<div class="exp-intro-did">あなたがしていたこと：</div>{items}'
    st.markdown(
        f'<div class="exp-intro {cls}">'
        f'<div class="exp-intro-head">{head}</div>'
        f"<div>{body}</div>"
        f"{did_html}"
        '<div class="exp-intro-foot">どうしてそうなったのか、'
        "このあと一緒に振り返りましょう。</div></div>",
        unsafe_allow_html=True,
    )


def render_explain_turning_points_story(tps):
    """分かれ目だった場面を、各シナリオの画面で再現しながら振り返る（v13）。"""
    if not tps:
        st.write("今回の道では、大きな分かれ目はありませんでした。"
                 "その慎重さが、あなたを守りました。")
        return
    if ss.scenario == "photo":
        st.image(PHOTO_ZOOM_IMG,
                 caption="写真を拡大すると…カップに書かれた「わくわくランド」の文字がはっきり読めてしまいます",
                 use_container_width=True)
    if ss.scenario == "game":
        for node_id, node, choice, tp in _game_tp_entries():
            _exp_scene_head(tp, choice["label"])
            _explain_game_scene(node_id, node, choice)
            _exp_tp_notes(tp)
        return
    hist_labels = [label for _, label in ss.history]
    for tp in tps:
        chosen = next((label for label in tp["labels"] if label in hist_labels),
                      tp["labels"][0])
        _exp_scene_head(tp, chosen)
        if ss.scenario == "photo":
            _explain_photo_scene(tp)
        else:
            _explain_locked_scene(tp)
        _exp_tp_notes(tp)


def render_explain_real_world_story(sc):
    """「本当の世界だったら」を、各シナリオの画面の中で吹き出しの連なりで見せる（v13）。

    文章（real_world）自体は変えず、段落ごとに吹き出しへ分けて表示するだけ。
    """
    paras = [p for p in sc["real_world"].split("\n\n") if p.strip()]
    if ss.scenario == "photo":
        ig_dm_screen("解説", "本当の世界だったら", "ふりかえり", "📖",
                     [("other", p) for p in paras], web=True, compact=True)
    elif ss.scenario == "locked":
        x_dm_screen("解説", "本当の世界だったら", "furikaeri", "📖",
                    [("other", p) for p in paras], web=True, compact=True)
    else:
        lines = [_fn_other("📖 ナレーション", "", p) for p in paras]
        st.markdown(_fn_frame("after", "".join(lines)), unsafe_allow_html=True)


# ============================================================
# サイドバー：常時ナビゲーション（ID入力後の全画面で表示）
# ============================================================
if ss.user_id:
    with st.sidebar:
        st.markdown(f"### あなたのID：{ss.user_id}")
        if ss.scenario is not None:
            st.caption(f"挑戦中：{SCENARIOS[ss.scenario]['title']}")
        if st.button("シナリオ選択に戻る", key="nav_to_select", use_container_width=True):
            reset_run_state()
            ss.screen = "select"
            st.rerun()
        if st.button("トップ（ID入力画面）に戻る", key="nav_to_top", use_container_width=True):
            reset_run_state()
            ss.user_id = ""
            ss.screen = "id"
            st.rerun()
        st.caption("※物語の途中で戻ると、その挑戦は終わります（記録は残ります）。")


# ============================================================
# 演出用の表示ヘルパー（スマホアプリ風の見せ方）
# ============================================================
# シナリオ1の写真はAI生成の遊園地写真（カップに「わくわくランド」の文字、assets/ig_station.jpg）。
# ファイル読み込みエラーを避けるためコードに埋め込む（assetsフォルダ不要）
import base64 as _b64
_PHOTO_B64 = (
    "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"
)
_PHOTO_ZOOM_B64 = (
    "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"
)
PHOTO_IMG = _b64.b64decode(_PHOTO_B64)
PHOTO_ZOOM_IMG = _b64.b64decode(_PHOTO_ZOOM_B64)


def app_header(app_name, clock, color):
    """スマホアプリのヘッダー風バー。"""
    st.markdown(
        f'<div class="phone-head" style="background-color:{color}">'
        f"<span>📱 {app_name}</span><span>{clock}　🔔　🔋</span></div>",
        unsafe_allow_html=True,
    )


def story_box(text):
    st.markdown(f'<div class="story">{text}</div>', unsafe_allow_html=True)


def post_card(head, meta, body, foot=""):
    foot_html = f'<div class="post-foot">{foot}</div>' if foot else ""
    body_html = f"\n{body}" if body else ""
    st.markdown(
        f'<div class="post-card"><span class="post-head">{head}</span>　'
        f'<span class="post-meta">{meta}</span>{body_html}{foot_html}</div>',
        unsafe_allow_html=True,
    )


def notify_bar(text):
    st.markdown(f'<div class="notify">🔔 {text}</div>', unsafe_allow_html=True)


def chat_bubble(role, name, avatar, time, text, read=False):
    """チャット/コメントの吹き出し（名前・時刻つき、自分の発言には既読表示）。"""
    with st.chat_message(role, avatar=avatar):
        st.markdown(f"**{name}**　<span style='opacity:.6'>{time}</span>",
                    unsafe_allow_html=True)
        st.markdown(text)
        if read:
            st.caption(f"既読 {time}")


# ---------- シナリオ1（写真）：Instagram風スマホ画面（v7・表示レイヤー） ----------
# 物語の本文・選択肢・記録まわりには触れず、場面の「見た目」だけを
# Instagram風のスマホ画面として描くための部品。

_IG_SVG_HEART = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.6l-1-1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21.2l7.8-7.8 1-1a5.5 5.5 0 0 0 0-7.8z"/></svg>'
)
_IG_SVG_COMMENT = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>'
)
_IG_SVG_SEND = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<line x1="22" y1="2" x2="11" y2="13"/>'
    '<path d="M22 2 15 22l-4-9-9-4z"/></svg>'
)
_IG_SVG_BOOKMARK = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>'
)
_IG_SVG_PLUS = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="3" width="18" height="18" rx="5"/>'
    '<line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/></svg>'
)
_IG_SVG_PHONE = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.79 19.79 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/></svg>'
)
_IG_SVG_VIDEO = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<polygon points="23 7 16 12 23 17 23 7"/>'
    '<rect x="1" y="5" width="15" height="14" rx="2"/></svg>'
)
_IG_SVG_MIC = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>'
    '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/>'
    '<line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>'
)
_IG_SVG_IMAGE = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="3" width="18" height="18" rx="2"/>'
    '<circle cx="8.5" cy="8.5" r="1.5"/>'
    '<polyline points="21 15 16 10 5 21"/></svg>'
)
_IG_SVG_SMILE = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="10"/>'
    '<path d="M8 14s1.5 2 4 2 4-2 4-2"/>'
    '<line x1="9" y1="9" x2="9.01" y2="9"/><line x1="15" y1="9" x2="15.01" y2="9"/></svg>'
)
_IG_SVG_SEARCH = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#8a8a8a" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="11" cy="11" r="7"/>'
    '<line x1="21" y1="21" x2="16.5" y2="16.5"/></svg>'
)
_IG_SVG_HOME = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 10.8 12 3l9 7.8"/>'
    '<path d="M5.5 9.3V21h13V9.3"/>'
    '<path d="M9.5 21v-6h5v6"/></svg>'
)
_IG_SVG_SEARCH_DARK = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="11" cy="11" r="7"/>'
    '<line x1="21" y1="21" x2="16.5" y2="16.5"/></svg>'
)
_IG_SVG_REELS = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="2.5" y="3" width="19" height="18" rx="4"/>'
    '<path d="M2.5 8.5h19"/><path d="M8.2 3l3.4 5.5M15.2 3l3.4 5.5"/>'
    '<path d="M10.2 12.1v4.8l4.4-2.4z" fill="#111" stroke="none"/></svg>'
)


def _ig_bottom_nav():
    """スマホ枠下部のナビゲーションバー（ホーム／検索／リール／ハート／プロフィール、装飾）。"""
    return (
        '<div class="ig-bottomnav">'
        + _IG_SVG_HOME + _IG_SVG_SEARCH_DARK + _IG_SVG_REELS + _IG_SVG_HEART
        + '<span class="ig-nav-ava">🙂</span></div>'
    )


def _ig_status_bar(clock):
    """スマホ画面上部のステータスバー（時刻・5G・電池）。"""
    return (
        f'<div class="ig-status"><span>{clock}</span>'
        '<span class="ig-status-icons"><span>5G</span><span>🔋</span></span></div>'
    )


def _ig_station_svg():
    """投稿写真のイラスト（遊園地で撮った写真。カップに「わくわくランド」の文字が見える）。"""
    return (
        '<svg viewBox="0 0 400 400" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="遊園地で撮った写真のイラスト">'
        '<defs><linearGradient id="igsky" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#8ec9ee"/><stop offset="1" stop-color="#e8f6ff"/>'
        '</linearGradient></defs>'
        '<rect x="0" y="0" width="400" height="400" fill="url(#igsky)"/>'
        '<circle cx="52" cy="52" r="24" fill="#ffd94d"/>'
        '<ellipse cx="312" cy="55" rx="46" ry="14" fill="#ffffff" opacity="0.85"/>'
        '<ellipse cx="98" cy="90" rx="38" ry="11" fill="#ffffff" opacity="0.7"/>'
        '<rect x="0" y="270" width="400" height="130" fill="#8fce6e"/>'
        '<rect x="120" y="330" width="160" height="70" fill="#d9c49a"/>'
        '<rect x="20" y="200" width="12" height="80" fill="#7a5a3a"/>'
        '<circle cx="26" cy="180" r="34" fill="#57a773"/>'
        '<rect x="362" y="190" width="12" height="90" fill="#7a5a3a"/>'
        '<circle cx="368" cy="168" r="30" fill="#57a773"/>'
        '<rect x="296" y="238" width="10" height="52" fill="#3f7fbf"/>'
        '<polygon points="306,238 372,290 372,306 306,262" fill="#f7b731"/>'
        '<rect x="288" y="228" width="26" height="10" rx="3" fill="#3f7fbf"/>'
        '<rect x="118" y="196" width="10" height="86" fill="#7a5a3a"/>'
        '<rect x="272" y="196" width="10" height="86" fill="#7a5a3a"/>'
        '<rect x="96" y="128" width="208" height="72" rx="8" fill="#c8a165" stroke="#7a5a3a" stroke-width="4"/>'
        '<text x="200" y="176" font-size="34" font-weight="bold" fill="#3a2a18" text-anchor="middle">わくわくランド</text>'
        '<rect x="36" y="308" width="72" height="10" rx="3" fill="#a9805a"/>'
        '<rect x="44" y="318" width="8" height="18" fill="#7a5a3a"/>'
        '<rect x="92" y="318" width="8" height="18" fill="#7a5a3a"/>'
        '<rect x="189" y="330" width="10" height="34" fill="#3a4a5a"/>'
        '<rect x="203" y="330" width="10" height="36" fill="#3a4a5a"/>'
        '<rect x="172" y="272" width="58" height="62" rx="10" fill="#d43d4d"/>'
        '<rect x="172" y="272" width="58" height="20" rx="10" fill="#b92f3e"/>'
        '<rect x="196" y="284" width="10" height="14" rx="3" fill="#f2c094"/>'
        '<circle cx="201" cy="252" r="20" fill="#4a3226"/>'
        '<path d="M181 252 a20 20 0 0 0 40 0 l0 8 a20 12 0 0 1 -40 0 z" fill="#f2c094"/>'
        '</svg>'
    )


_IG_STATION_PHOTO_CACHE = None


def _ig_station_photo_html():
    """投稿写真（実写風画像 assets/ig_station.jpg）を base64 埋め込みの <img> で返す。

    Streamlit Cloud でも確実に表示できるよう、ファイル参照ではなく
    data URI で埋め込む。画像が読み込めない場合は SVG イラストに
    フォールバックする。
    """
    global _IG_STATION_PHOTO_CACHE
    if _IG_STATION_PHOTO_CACHE is None:
        try:
            import base64 as _b64mod

            _path = os.path.join(BASE_DIR, "assets", "ig_station.jpg")
            with open(_path, "rb") as _f:
                _data = _b64mod.b64encode(_f.read()).decode("ascii")
            _IG_STATION_PHOTO_CACHE = (
                '<img src="data:image/jpeg;base64,' + _data + '" '
                'alt="遊園地で撮った写真" />'
            )
        except Exception:
            _IG_STATION_PHOTO_CACHE = ""
    if _IG_STATION_PHOTO_CACHE:
        return _IG_STATION_PHOTO_CACHE
    return _ig_station_svg()


_IG_STRANGER_AVATAR_CACHE = None


def _ig_stranger_avatar_html():
    """tabibito88（知らない人）のプロフィール写真を base64 埋め込みの <img> で返す。

    いかにも怪しいアイコンに見えないよう、自然な人物写真
    （components/ig_photo/stranger.jpg）を使う。投稿写真と同じく
    data URI で埋め込む。読み込めない場合は空文字を返し、
    呼び出し側は従来の絵文字アイコンのままにする。
    """
    global _IG_STRANGER_AVATAR_CACHE
    if _IG_STRANGER_AVATAR_CACHE is None:
        try:
            import base64 as _b64mod

            _path = os.path.join(
                BASE_DIR, "components", "ig_photo", "stranger.jpg")
            with open(_path, "rb") as _f:
                _data = _b64mod.b64encode(_f.read()).decode("ascii")
            _IG_STRANGER_AVATAR_CACHE = (
                '<img src="data:image/jpeg;base64,' + _data + '" alt="" />'
            )
        except Exception:
            _IG_STRANGER_AVATAR_CACHE = ""
    return _IG_STRANGER_AVATAR_CACHE


def _ig_comment_rows(comments):
    """コメント行のHTMLを組み立てる。comments は (アバター絵文字, ユーザー名, 本文, 時刻[, 警告フラグ])。"""
    rows = []
    for c in comments:
        avatar, user, text, time = c[0], c[1], c[2], c[3]
        alert = " alert" if len(c) > 4 and c[4] else ""
        if user == "tabibito88":
            # 知らない人のアイコンだけは自然なプロフィール写真にする
            # （写真は .ig-ava の丸枠いっぱいに重なって表示される）
            _img = _ig_stranger_avatar_html()
            if _img:
                avatar = avatar + _img
        rows.append(
            f'<div class="ig-comment{alert}"><span class="ig-ava">{avatar}</span>'
            f'<span><b>{_html.escape(user)}</b> {_html.escape(text)}'
            f'<span class="tm">{time}</span></span></div>'
        )
    return "".join(rows)


def _ig_web_nav():
    """Instagram Web版の左ナビ列（広い幅でのみCSSで表示される装飾）。"""
    return (
        '<div class="igw-nav">'
        '<div class="igw-logo">Instagram</div>'
        '<div class="igw-navitem active">' + _IG_SVG_HOME + "<span>ホーム</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_SEARCH + "<span>検索</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_REELS + "<span>リール</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_SEND + "<span>メッセージ</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_HEART + "<span>お知らせ</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_PLUS + "<span>作成</span></div>"
        '<div class="igw-navitem"><span class="ig-ava">🙂</span><span>プロフィール</span></div>'
        "</div>"
    )


def _ig_web_aside():
    """Instagram Web版の右おすすめ列（広い幅でのみ表示される装飾）。"""
    return (
        '<div class="igw-aside">'
        '<div class="igw-profile"><span class="ig-ava big">🙂</span>'
        '<div class="who"><b>sora_photo</b><div style="color:#8a8a8a;font-size:0.85rem">そら</div></div>'
        '<span class="follow" style="margin-left:auto;color:#0095f6;font-size:0.82rem;font-weight:700">切り替える</span></div>'
        '<div class="igw-sug-head"><span>おすすめ</span><span>すべて見る</span></div>'
        '<div class="igw-sug"><span class="ig-ava">🌸</span><div class="who"><b>yui_chan</b><div>フォロワー：riku_55</div></div><span class="follow">フォローする</span></div>'
        '<div class="igw-sug"><span class="ig-ava">🌷</span><div class="who"><b>sakura_saku</b><div>フォロワー：yui_chan</div></div><span class="follow">フォローする</span></div>'
        '<div class="igw-sug"><span class="ig-ava">⚽</span><div class="who"><b>riku_55</b><div>おすすめ</div></div><span class="follow">フォローする</span></div>'
        '<div class="igw-foot">この画面は練習用の再現です<br>実際のInstagramではありません</div>'
        "</div>"
    )


def _ig_wrap_web(phone_html, compact=False):
    """スマホ枠をWeb版レイアウト（左ナビ＋中央列＋右おすすめ列）で包む。

    狭い幅ではラッパーが display:contents になり、従来のスマホ版の
    見た目のままになる。広い幅でのみWeb版の配置になる（CSS側で切替）。

    compact=True（解説など狭いコンテナ内での再現用）の場合は、ビューポート
    幅によらず「アイコンのみの細いナビ列＋フィード列」の2列に固定する
    専用クラスを付ける（コンテナが狭いのに3列が発動して潰れるのを防ぐ）。
    """
    cls = "igw igw-compact" if compact else "igw"
    return f'<div class="{cls}">' + _ig_web_nav() + phone_html + _ig_web_aside() + "</div>"


def ig_post_screen(clock, caption, likes=None, comments=(), draft=False, post_time="17:05",
                   web=False, compact=False):
    """Instagramの投稿画面風に、写真・キャプション・コメントをスマホ枠で表示する。"""
    if draft:
        likes_html = '<div class="ig-draft">下書き ・ まだ投稿していません</div>'
        sub_html = "下書き ・ フォロワー 58人"
    else:
        likes_html = f'<div class="ig-likes">いいね！{likes}件</div>'
        sub_html = "フォロワー 58人"
    comments_html = ""
    if comments:
        comments_html = (
            '<div class="ig-comments">' + _ig_comment_rows(comments) + "</div>"
            '<div class="ig-addcomment"><span class="ig-ava">🙂</span><span>コメントを追加…</span></div>'
        )
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-topbar"><span class="ig-logo">Instagram</span>'
        + '<span class="ig-top-icons">' + _IG_SVG_PLUS + _IG_SVG_HEART
        + _IG_SVG_SEND + '</span></div>'
        + '<div class="ig-profile"><div class="ig-avatar"><span>🙂</span></div>'
        + '<div><div class="ig-username">sora_photo</div>'
        + f'<div class="ig-sub">{sub_html}</div></div>'
        + '<div class="ig-dots">•••</div></div>'
        + '<div class="ig-photo">' + _ig_station_photo_html() + "</div>"
        + '<div class="ig-actions">' + _IG_SVG_HEART + _IG_SVG_COMMENT + _IG_SVG_SEND
        + '<span class="ig-spacer"></span>' + _IG_SVG_BOOKMARK + "</div>"
        + likes_html
        + f'<div class="ig-caption"><b>sora_photo</b> {_html.escape(caption)}</div>'
        + comments_html
        + f'<div class="ig-posttime">{post_time}</div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(_ig_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def ig_comments_screen(clock, comments):
    """Instagramのコメント欄だけをスマホ枠で表示する（結末画面用）。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-comment-head">コメント</div>'
        + '<div class="ig-comments">' + _ig_comment_rows(comments) + "</div>"
        + '<div class="ig-addcomment"><span class="ig-ava">🙂</span><span>コメントを追加…</span></div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def ig_dm_screen(clock, name, sub, avatar, messages, time_divider=None, web=False,
                 compact=False):
    """InstagramのDM画面風に、吹き出しでメッセージを表示する。messages は (\"other\"/\"me\", 本文)。"""
    rows = []
    for who, text in messages:
        if who == "me":
            rows.append(
                f'<div class="ig-msg-row"><div class="ig-msg me">{_html.escape(text)}</div></div>'
            )
        else:
            rows.append(
                f'<div class="ig-msg-row"><span class="ig-ava">{avatar}</span>'
                f'<div class="ig-msg">{_html.escape(text)}</div></div>'
            )
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-dm-head"><span class="ig-back">‹</span>'
        + f'<div class="ig-avatar sm plain"><span>{avatar}</span></div>'
        + f'<div><div class="ig-username">{_html.escape(name)}</div>'
        + f'<div class="ig-sub">{_html.escape(sub)}</div></div>'
        + '<span class="ig-dm-head-icons">' + _IG_SVG_PHONE + _IG_SVG_VIDEO + '</span></div>'
        + '<div class="ig-dm-body">'
        + (f'<div class="ig-time-divider">{_html.escape(time_divider)}</div>' if time_divider else "")
        + "".join(rows) + "</div>"
        + '<div class="ig-dm-input"><span>メッセージ…</span>'
        + '<span class="ig-input-icons">' + _IG_SVG_MIC + _IG_SVG_IMAGE + _IG_SVG_SMILE + '</span></div>'
        + "</div>"
    )
    st.markdown(_ig_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def ig_dm_list_screen(clock, web=False, compact=False):
    """InstagramのDM一覧風に、知らないアカウントからの未読メッセージを表示する。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-dm-list-head"><span class="ig-username" style="font-size:1.15rem">sora_photo ▾</span>'
        + '<span class="ig-top-icons">' + _IG_SVG_PLUS + "</span></div>"
        + '<div class="ig-search">' + _IG_SVG_SEARCH + '　検索</div>'
        + '<div class="ig-dm-row unread"><span class="ig-ava big">👤</span>'
        + '<div><div class="ig-username">知らないアカウント</div>'
        + '<div class="prev">新しいメッセージが届いています ・ 16:40</div></div>'
        + '<span class="ig-unread-dot"></span></div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(_ig_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


# ---------- v8: 写真シナリオの選択肢をInstagram風にする（表示のみ） ----------
# 選択肢ボタン自体は従来のStreamlitボタンのまま（ラベル＝ログ記録に使うため不変）。
# ここでは「ページ背景＋ボタン見た目」のCSSと、場面の文脈に合わせた
# 入力欄風バーの装飾だけを差し込む。
_IG_CHOICE_CONTEXTS = {
    "start": "post",        # 場面1：投稿前の操作
    "posted": "comment",    # 場面2：コメントへの返信
    "friends": "comment",   # 場面3：コメントへの返信
    "stranger": "comment",  # 場面4：知らない人のコメントへの返信
    "after_vague": "dm",    # 場面5：DMが届いた場面
}

_IG_CHOICE_CSS_COMMON = (
    '[data-testid="stAppViewContainer"] { background-color: rgba(127, 127, 127, 0.05); }'
    '[data-testid="stAppViewContainer"] .stButton { max-width: 400px; margin: 0.4rem auto; }'
    '[data-testid="stAppViewContainer"] .stButton > button {'
    ' font-size: 1.08rem; font-weight: 600; padding: 0.62rem 1.1rem;'
    ' white-space: normal; height: auto; text-align: left; line-height: 1.5;'
    ' transition: background-color 0.15s ease, border-color 0.15s ease,'
    ' color 0.15s ease, transform 0.1s ease; }'
    '[data-testid="stAppViewContainer"] .stButton > button:active {'
    ' transform: scale(0.985); }'
)
_IG_CHOICE_CSS_BY_CONTEXT = {
    # 投稿画面の操作：白地＋細枠のリスト風ボタン
    "post": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #111111;'
        ' border: 1.5px solid #dbdbdb; border-radius: 12px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #0095f6; color: #0095f6; background-color: #ffffff; }'
    ),
    "plain": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #111111;'
        ' border: 1.5px solid #dbdbdb; border-radius: 12px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #0095f6; color: #0095f6; background-color: #ffffff; }'
    ),
    # コメント返信：入力欄の下に並ぶ返信候補チップ風ボタン
    "comment": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #efefef; color: #111111;'
        ' border: 1.5px solid #efefef; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' background-color: #e2f0fd; border-color: #0095f6; color: #111111; }'
    ),
    # DM：メッセージ入力欄まわりの候補風ボタン
    "dm": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #111111;'
        ' border: 1.5px solid #dbdbdb; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #962fbf; color: #962fbf; background-color: #ffffff; }'
    ),
}


def _ig_choice_style(context):
    """写真シナリオ画面用に、背景と選択肢ボタンの見た目をInstagram風にするCSSを差し込む。"""
    css = _IG_CHOICE_CSS_COMMON + _IG_CHOICE_CSS_BY_CONTEXT.get(
        context, _IG_CHOICE_CSS_BY_CONTEXT["plain"])
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _ig_simple_button_style():
    """結末・「その後」画面の次へ進むボタンを、スマホ枠と同じ幅のInstagram風ボタンにする。"""
    _ig_choice_style("post")


def _ig_choice_bar(context):
    """選択肢ボタンの上に、場面の文脈に合わせた入力欄風バーを表示する（装飾）。"""
    if context == "post":
        st.markdown(
            '<div class="ig-sharebar"><span>‹　新規投稿</span>'
            '<span class="share">シェア</span></div>',
            unsafe_allow_html=True,
        )
    elif context == "comment":
        st.markdown(
            '<div class="ig-choicebar"><span class="ph">'
            '<span class="ig-ava">🙂</span>コメントを追加…</span>'
            '<span class="ig-input-icons">' + _IG_SVG_SMILE + "</span></div>",
            unsafe_allow_html=True,
        )
    elif context == "dm":
        st.markdown(
            '<div class="ig-choicebar"><span class="ph">メッセージ…</span>'
            '<span class="ig-input-icons">'
            + _IG_SVG_MIC + _IG_SVG_IMAGE + _IG_SVG_SMILE + "</span></div>",
            unsafe_allow_html=True,
        )


# ---------- シナリオ1（写真）：SNS投稿モック ----------
PHOTO_CLOCKS = {
    "start": "17:02",
    "posted": "17:20",
    "friends": "17:26",
    "stranger": "17:32",
}


def render_photo_play(node_id, node):
    clock = PHOTO_CLOCKS.get(node_id, "3日後 16:40")
    story_box(node["text"])
    st.write("")
    caption = "夏休みきたー！激アツ！！今日はみんなでわくわくランドいってきた！楽しかったー！！✨"
    if node_id == "start":
        # 場面1：投稿前の下書きを、Instagramの投稿画面風スマホ枠で表示する
        ig_post_screen(clock, caption, draft=True, web=True)
    elif node_id == "posted":
        notify_bar("あなたの投稿に、いいねとコメントがつきました")
        ig_post_screen(
            clock, caption, likes=12, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！わたしが撮った写真、よく撮れてるでしょ✨", "17:20"),
                ("⚽", "riku_55", "わくわくランドだね！ぼくも夏休みに行ったよ", "17:23"),
            ],
            web=True,
        )
    elif node_id == "friends":
        notify_bar("いいねが増えています（♡ 12 → 21）")
        ig_post_screen(
            clock, caption, likes=21, post_time="17:05",
            comments=[
                ("🌷", "sakura_saku", "写真うまい！何で撮ったの？", "17:25"),
                ("🌸", "yui_chan", "わたしが撮ったんだよ〜📷　ほめてほめて！", "17:26"),
            ],
            web=True,
        )
    elif node_id == "stranger":
        ig_post_screen(
            clock, caption, likes=26, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！楽しそう〜✨", "17:20"),
                ("🌷", "sakura_saku", "写真うまい！", "17:25"),
                ("🕶️", "tabibito88", "すごいいい写真！✨ もしかして地元の子？バスで来たの？", "17:32"),
            ],
            web=True,
        )
    elif node_id == "after_vague":
        # 場面5（ぼかし返信ルート）：知らないアカウントからDMが届いた場面
        ig_dm_list_screen(clock, web=True)
    # 選択肢ボタン（この後にメイン側で描画される）を、場面の文脈に合わせた
    # Instagram風の見た目にする（ボタン自体とラベルは従来のまま）
    _context = _IG_CHOICE_CONTEXTS.get(node_id, "plain")
    _ig_choice_style(_context)
    _ig_choice_bar(_context)


# ---------- v11: 写真シナリオを「Instagramの中で進める」カスタムコンポーネント ----------
# 従来描画は「地の文（story_box）＋Instagram風画面の貼り付け＋外側のStreamlit
# ボタン」で、Instagramの画面が貼ってあるだけに見えた。そこでプレイ中は、
# 物語も選択もスマホ枠の中で完結させる専用コンポーネント
# （components/ig_photo/）に画面仕様と選択肢を渡し、タップされた選択肢の
# インデックスだけを返してもらう。ログ記録と分岐は従来の choose() /
# append_log の経路をそのまま使う（選択肢ラベル・stage・結末ラベルは不変）。
# USE_IG_PHOTO_COMPONENT を False にすると従来描画（render_photo_play）に
# 戻る。コンポーネントを宣言できない場合も自動で従来描画にフォールバックする。
import streamlit.components.v1 as _components

USE_IG_PHOTO_COMPONENT = True

try:
    _IG_PHOTO_COMPONENT = _components.declare_component(
        "ig_photo",
        path=os.path.join(BASE_DIR, "components", "ig_photo"),
    )
except Exception:
    _IG_PHOTO_COMPONENT = None


def _ig_photo_screen_spec(node_id, node):
    """写真シナリオの現在ノードを、IGコンポーネント用の画面仕様（辞書）に変換する。

    表示内容（本文・コメント・いいね数など）は従来の render_photo_play と
    揃えてある。コンポーネント側はこの仕様をスマホ枠の中だけで描画する。
    """
    caption = "夏休みきたー！激アツ！！今日はみんなでわくわくランドいってきた！楽しかったー！！✨"
    if node_id == "start":
        screen = {"type": "composer", "caption": caption}
        context = "post"
    elif node_id == "posted":
        screen = {
            "type": "post", "caption": caption, "likes": 12, "post_time": "17:05",
            "notify": "あなたの投稿に、いいねとコメントがつきました",
            "comments": [
                ["🌸", "yui_chan", "いい写真！わたしが撮った写真、よく撮れてるでしょ✨", "17:20"],
                ["⚽", "riku_55", "わくわくランドだね！ぼくも夏休みに行ったよ", "17:23"],
            ],
        }
        context = "comment"
    elif node_id == "friends":
        screen = {
            "type": "post", "caption": caption, "likes": 21, "post_time": "17:05",
            "notify": "いいねが増えています（♡ 12 → 21）",
            "comments": [
                ["🌷", "sakura_saku", "写真うまい！何で撮ったの？", "17:25"],
                ["🌸", "yui_chan", "わたしが撮ったんだよ〜📷　ほめてほめて！", "17:26"],
            ],
        }
        context = "comment"
    elif node_id == "stranger":
        screen = {
            "type": "post", "caption": caption, "likes": 26, "post_time": "17:05",
            "comments": [
                ["🌸", "yui_chan", "いい写真！楽しそう〜✨", "17:20"],
                ["🌷", "sakura_saku", "写真うまい！", "17:25"],
                ["🕶️", "tabibito88", "すごいいい写真！✨ もしかして地元の子？バスで来たの？", "17:32"],
            ],
        }
        context = "comment"
    elif node_id == "after_vague":
        screen = {"type": "dm_list"}
        context = "dm"
    else:
        # after_reply / after_quiet：現実の場面はストーリー風の全画面で見せる
        screen = {"type": "scene"}
        context = "scene"
    return {
        "node": node_id,
        "attempt": ss.attempt,
        "can_back": bool(ss.node_path),
        "stage": node.get("stage", ""),
        "text": node.get("text", ""),
        "clock": PHOTO_CLOCKS.get(node_id, "3日後 16:40"),
        "context": context,
        "screen": screen,
        "choices": [
            {"index": i, "label": c["label"]}
            for i, c in enumerate(node.get("choices", []))
        ],
    }


def render_photo_play_component(node_id, node):
    """写真シナリオのプレイ画面をIGコンポーネントで描画する。

    描画できたら True を返す（選択もコンポーネント内で処理される）。
    使えない場合は False を返し、呼び出し側が従来描画にフォールバックする。
    """
    if not USE_IG_PHOTO_COMPONENT or _IG_PHOTO_COMPONENT is None:
        return False
    spec = _ig_photo_screen_spec(node_id, node)
    value = _IG_PHOTO_COMPONENT(
        spec=spec, key=f"ig_photo_{ss.attempt}_{node_id}", default=None)
    if isinstance(value, dict) and value.get("node") == node_id \
            and value.get("attempt") == ss.attempt:
        # 同じタップが再レンダリングで二重にログ記録されないよう、
        # タップごとの nonce で一度だけ処理する
        nonce = value.get("nonce")
        done_nonces = ss.setdefault("ig_nonces", [])
        if value.get("back"):
            # 「前の場面に戻る」：ログは書かず、場面だけを巻き戻す
            if nonce and nonce not in done_nonces:
                done_nonces.append(nonce)
                go_back_one_scene()
            return True
        idx = value.get("choice_index")
        if nonce and nonce not in done_nonces \
                and isinstance(idx, int) and 0 <= idx < len(node["choices"]):
            done_nonces.append(nonce)
            choose(node["choices"][idx])  # ログ記録・分岐は従来どおり（内部で再描画）
    return True


def render_photo_ending():
    _ig_simple_button_style()
    if ss.ending_node == "end_trap":
        notify_bar("コメントがさらに増えています…")
        ig_comments_screen(
            "18:03",
            comments=[
                ("🕶️", "tabibito88", "やっぱり地元の子だね", "17:45"),
                ("👤", "dareka", "帰り道もだいたい分かるかも…", "17:52"),
                ("🌸", "yui_chan", "ねえ、大丈夫…？知らない人に声をかけられたって本当？", "18:03"),
            ],
        )
    elif ss.ending_node == "end_caution":
        notify_bar("知らないアカウントからメッセージが届きました")
        ig_dm_screen(
            "07:58", "知らないアカウント", "フォローしていないアカウント", "👤",
            [("other", "わくわくランドの近くの子だよね？写真、見たよ")],
            time_divider="今日 07:58",
        )


# ---------- シナリオ2（鍵垢）：X風スマホ画面（v9・表示レイヤー） ----------
# 物語の本文・選択肢・記録まわりには触れず、場面の「見た目」だけを
# X（旧Twitter）風のスマホ画面として描くための部品。
# 選択肢ボタン自体は従来のStreamlitボタンのまま（ラベル＝ログ記録に使うため不変）。

_X_SVG_REPLY = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>'
)
_X_SVG_REPOST = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<polyline points="17 1 21 5 17 9"/>'
    '<path d="M3 11V9a4 4 0 0 1 4-4h14"/>'
    '<polyline points="7 23 3 19 7 15"/>'
    '<path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg>'
)
_X_SVG_HEART = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.6l-1-1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21.2l7.8-7.8 1-1a5.5 5.5 0 0 0 0-7.8z"/></svg>'
)
_X_SVG_VIEWS = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 3v18h18"/>'
    '<line x1="8" y1="17" x2="8" y2="11"/><line x1="13" y1="17" x2="13" y2="7"/>'
    '<line x1="18" y1="17" x2="18" y2="13"/></svg>'
)
_X_SVG_BOOKMARK = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>'
)
_X_SVG_SHARE = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M12 15V3"/><polyline points="7 8 12 3 17 8"/>'
    '<path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7"/></svg>'
)
_X_SVG_HOME = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 10.8 12 3l9 7.8"/>'
    '<path d="M5.5 9.3V21h13V9.3"/>'
    '<path d="M9.5 21v-6h5v6"/></svg>'
)
_X_SVG_SEARCH = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="11" cy="11" r="7"/>'
    '<line x1="21" y1="21" x2="16.5" y2="16.5"/></svg>'
)
_X_SVG_BELL = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M18 8a6 6 0 1 0-12 0c0 7-3 8-3 8h18s-3-1-3-8"/>'
    '<path d="M13.7 20a2 2 0 0 1-3.4 0"/></svg>'
)
_X_SVG_MAIL = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="2" y="4" width="20" height="16" rx="2"/>'
    '<path d="m22 7-10 6L2 7"/></svg>'
)
_X_SVG_SPARKLE = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="#0f1419">'
    '<path d="M12 3l1.9 5.8L20 10l-6.1 1.2L12 17l-1.9-5.8L4 10l6.1-1.2z"/></svg>'
)
_X_SVG_LOCK = (
    '<svg class="x-lock" viewBox="0 0 24 24" fill="#0f1419">'
    '<path d="M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 0 0-5-5zm-3 8V7a3 3 0 1 1 6 0v3H9z"/></svg>'
)
_X_SVG_FEATHER = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#ffffff" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20.24 12.24a6 6 0 0 0-8.49-8.49L5 10.5V19h8.5z"/>'
    '<line x1="16" y1="8" x2="2" y2="22"/><line x1="17.5" y1="15" x2="9" y2="15"/></svg>'
)
_X_SVG_IMAGE = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#1d9bf0" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="3" width="18" height="18" rx="2"/>'
    '<circle cx="8.5" cy="8.5" r="1.5"/>'
    '<polyline points="21 15 16 10 5 21"/></svg>'
)


def _x_status_bar(clock):
    """X風スマホ画面上部のステータスバー（時刻・5G・電池）。"""
    return (
        f'<div class="x-status"><span>{clock}</span>'
        '<span class="x-status-icons"><span>5G</span><span>🔋</span></span></div>'
    )


def _x_top_home():
    """Xのホーム画面の上部バー（自分のアイコン＋𝕏ロゴ＋スパークル）。"""
    return (
        '<div class="x-topbar"><span class="x-top-ava">🙂</span>'
        '<span class="x-logo">𝕏</span>'
        '<span class="x-top-side">' + _X_SVG_SPARKLE + "</span></div>"
    )


def _x_tabs():
    """Xのホーム画面のタブ（おすすめ／フォロー中）。"""
    return (
        '<div class="x-tabs"><span class="x-tab">おすすめ</span>'
        '<span class="x-tab active">フォロー中</span></div>'
    )


def _x_fab():
    """右下の投稿ボタン（＋）風の装飾。"""
    return '<div class="x-fab">' + _X_SVG_FEATHER + "</div>"


def _x_bottom_nav(badge_msg=False, badge_bell=None):
    """X風スマホ枠下部のナビゲーション（ホーム／検索／通知／メッセージ、装飾）。"""
    bell = (
        '<span class="x-nav-item">' + _X_SVG_BELL
        + (f'<span class="x-nav-badge">{badge_bell}</span>' if badge_bell else "")
        + "</span>"
    )
    mail = (
        '<span class="x-nav-item">' + _X_SVG_MAIL
        + ('<span class="x-nav-badge">1</span>' if badge_msg else "")
        + "</span>"
    )
    return (
        '<div class="x-bottomnav">' + _X_SVG_HOME + _X_SVG_SEARCH + bell + mail + "</div>"
    )


def _x_detail_head(title, sub=None):
    """Xの詳細画面の見出し（戻る矢印＋タイトル）。"""
    return (
        '<div class="x-detail-head"><span class="x-back">‹</span><div>'
        f'<div class="x-detail-title">{_html.escape(title)}</div>'
        + (f'<div class="x-detail-sub">{_html.escape(sub)}</div>' if sub else "")
        + "</div></div>"
    )


def _x_post_html(avatar, name, username, time, body, replies=None, reposts=None,
                 likes=None, views=None, locked=False, rt_on=False, like_on=False,
                 attach=None, alert=False, big=False, detail_time=None):
    """Xのポスト1件分のHTMLを返す（アイコン行つき）。"""
    lock = _X_SVG_LOCK if locked else ""
    rt_cls = "x-act on-rt" if rt_on else "x-act"
    like_cls = "x-act on-like" if like_on else "x-act"
    actions = (
        '<div class="x-actions">'
        f'<span class="x-act">{_X_SVG_REPLY}<span>{replies or ""}</span></span>'
        f'<span class="{rt_cls}">{_X_SVG_REPOST}<span>{reposts or ""}</span></span>'
        f'<span class="{like_cls}">{_X_SVG_HEART}<span>{likes or ""}</span></span>'
        f'<span class="x-act">{_X_SVG_VIEWS}<span>{views or ""}</span></span>'
        '<span class="x-act-set">' + _X_SVG_BOOKMARK + _X_SVG_SHARE + "</span></div>"
    )
    body_cls = "x-body big" if big else "x-body"
    time_html = f'<div class="x-post-time">{_html.escape(detail_time)}</div>' if detail_time else ""
    cls = "x-post alert" if alert else "x-post"
    return (
        f'<div class="{cls}"><span class="x-ava">{avatar}</span>'
        '<div class="x-post-main"><div class="x-name-row">'
        f'<span class="x-name">{_html.escape(name)}</span>' + lock
        + f'<span class="x-handle">@{_html.escape(username)} · {_html.escape(time)}</span>'
        '<span class="x-dots">•••</span></div>'
        f'<div class="{body_cls}">{_html.escape(body)}</div>'
        + (attach or "") + time_html + actions + "</div></div>"
    )


def _x_mini_post_html(avatar, name, username, time, body, locked=False):
    """引用・スクリーンショット用の小さいポスト表示（アクション行なし）。"""
    lock = _X_SVG_LOCK if locked else ""
    return (
        '<div class="x-name-row">'
        f'<span class="x-ava sm">{avatar}</span>'
        f'<span class="x-name">{_html.escape(name)}</span>' + lock
        + f'<span class="x-handle">@{_html.escape(username)} · {_html.escape(time)}</span></div>'
        f'<div class="x-body">{_html.escape(body)}</div>'
    )


def _x_shot_html(caption=None):
    """鍵アカ投稿のスクリーンショット（画像添付風）のHTMLを返す。"""
    inner = _x_mini_post_html(
        "🙂", "そらの裏アカ", "sora_ura", "22:14",
        "あいつ、ほんとにむかつく。もう知らない…💢", locked=True)
    cap = f'<div class="x-shot-cap">{_html.escape(caption)}</div>' if caption else ""
    return (
        '<div class="x-shot"><div class="x-shot-label">📷 スクリーンショット</div>'
        + inner + cap + "</div>"
    )


def _x_web_nav():
    """X Web版の左ナビ列（広い幅でのみCSSで表示される装飾）。"""
    return (
        '<div class="x-nav">'
        '<div class="x-nav-logo">𝕏</div>'
        '<div class="x-nav-item active">' + _X_SVG_HOME
        + '<span class="x-nav-label">ホーム</span></div>'
        '<div class="x-nav-item">' + _X_SVG_SEARCH
        + '<span class="x-nav-label">話題を検索</span></div>'
        '<div class="x-nav-item">' + _X_SVG_BELL
        + '<span class="x-nav-label">通知</span></div>'
        '<div class="x-nav-item">' + _X_SVG_MAIL
        + '<span class="x-nav-label">メッセージ</span></div>'
        '<div class="x-nav-item"><span class="x-top-ava">🙂</span>'
        + '<span class="x-nav-label">プロフィール</span></div>'
        '<div class="x-nav-postbtn">ポストする</div>'
        '<div class="x-nav-profile"><span class="x-ava sm">🙂</span>'
        '<span class="who"><span class="nm">そらの裏アカ</span><br>'
        '<span class="hd">@sora_ura</span></span></div>'
        "</div>"
    )


def _x_web_aside():
    """X Web版の右サイドバー（検索・トレンド・おすすめ、装飾）。"""
    return (
        '<div class="x-aside">'
        '<div class="x-aside-search">' + _X_SVG_SEARCH + "<span>検索</span></div>"
        '<div class="x-aside-box"><div class="x-aside-title">いまどうなってる？</div>'
        '<div class="x-aside-trend"><div class="cat">学校のトレンド</div>'
        '<div class="kw">#情報モラル</div><div class="cnt">1,204件のポスト</div></div>'
        '<div class="x-aside-trend"><div class="cat">テクノロジーのトレンド</div>'
        '<div class="kw">スクリーンショット</div><div class="cnt">8,932件のポスト</div></div>'
        '<div class="x-aside-trend"><div class="cat">学校のトレンド</div>'
        '<div class="kw">#鍵アカ</div><div class="cnt">2,317件のポスト</div></div>'
        "</div>"
        '<div class="x-aside-box"><div class="x-aside-title">おすすめユーザー</div>'
        '<div class="x-aside-user"><span class="x-ava sm">🌸</span>'
        '<span class="who"><span class="nm">ゆい</span><br>'
        '<span class="hd">@yui_chan</span></span>'
        '<span class="x-aside-followbtn">フォロー</span></div>'
        '<div class="x-aside-user"><span class="x-ava sm">💬</span>'
        '<span class="who"><span class="nm">みく</span><br>'
        '<span class="hd">@miku_chan</span></span>'
        '<span class="x-aside-followbtn">フォロー</span></div>'
        "</div>"
        '<div class="x-aside-foot">この画面は練習用の再現です<br>'
        "実際のXではありません</div>"
        "</div>"
    )


def _x_wrap_web(phone_html, compact=False):
    """スマホ枠をWeb版レイアウト（左ナビ＋中央列＋右サイドバー）で包む。

    狭い幅ではラッパーが display:contents になり、従来のスマホ版の
    見た目のままになる。広い幅でのみ3カラムになる（CSS側で切替）。

    compact=True（解説など狭いコンテナ内での再現用）の場合は、ビューポート
    幅によらず「アイコンのみの細いナビ列＋タイムライン列」の2列に固定する
    専用クラスを付ける（IG版 igw-compact と同じ理由）。
    """
    cls = "x-web x-web-compact" if compact else "x-web"
    return f'<div class="{cls}">' + _x_web_nav() + phone_html + _x_web_aside() + "</div>"


def x_home_screen(clock, inner, tabs=True, fab=True, badge_msg=False, badge_bell=None,
                  web=False, compact=False):
    """Xのホーム（タイムライン）画面風に、ポスト群をスマホ枠で表示する。"""
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + _x_top_home()
        + (_x_tabs() if tabs else "")
        + inner
        + (_x_fab() if fab else "")
        + _x_bottom_nav(badge_msg=badge_msg, badge_bell=badge_bell)
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_detail_screen(clock, title, sub, inner, web=False, compact=False):
    """Xの詳細画面（ポストのスレッド表示など）風にスマホ枠で表示する。"""
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + _x_detail_head(title, sub)
        + inner
        + _x_bottom_nav()
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_profile_screen(clock, web=False, compact=False):
    """鍵付きアカウントのプロフィール画面風にスマホ枠で表示する（場面1用）。"""
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + '<div class="x-detail-head"><span class="x-back">‹</span><div>'
        + '<div class="x-detail-title">そらの裏アカ ' + _X_SVG_LOCK + "</div>"
        + '<div class="x-detail-sub">3件のポスト</div></div></div>'
        + '<div class="x-cover"></div>'
        + '<div class="x-profile-body"><div class="x-profile-top">'
        + '<span class="x-ava big">🙂</span>'
        + '<span class="x-followbtn">プロフィールを編集</span></div>'
        + '<div class="x-profile-name">そらの裏アカ ' + _X_SVG_LOCK + "</div>"
        + '<div class="x-profile-handle">@sora_ura</div>'
        + '<div class="x-locknote"><span>🔒</span><span>'
        + '<span class="ttl">鍵付きアカウント</span><br>'
        + "ポストはフォロワーだけが見られます。フォロワー以外の人には、"
        + "ポストの内容は表示されません。</span></div>"
        + '<div class="x-counts"><span><b>8</b> フォロー中</span>'
        + '<span><b>12</b> フォロワー</span></div>'
        + "</div>"
        + '<div class="x-follower-list"><span class="ttl">フォロワー（12人）</span><br>'
        + "ゆい、みく、りく、さくら…ほか8人</div>"
        + _x_bottom_nav()
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_dm_screen(clock, name, username, avatar, messages, attachment=None,
                time_divider=None, web=False, compact=False):
    """XのDM画面風に、吹き出しでメッセージを表示する。messages は ("other"/"me", 本文)。"""
    rows = []
    if time_divider:
        rows.append(f'<div class="x-msg-time">{_html.escape(time_divider)}</div>')
    for who, text in messages:
        if who == "me":
            rows.append(
                f'<div class="x-msg-row"><div class="x-msg me">{_html.escape(text)}</div></div>'
            )
        else:
            rows.append(
                f'<div class="x-msg-row"><span class="x-ava sm">{avatar}</span>'
                f'<div class="x-msg">{_html.escape(text)}</div></div>'
            )
    if attachment:
        rows.append(attachment)
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + '<div class="x-detail-head"><span class="x-back">‹</span>'
        + f'<span class="x-ava sm">{avatar}</span><div>'
        + f'<div class="x-detail-title">{_html.escape(name)}</div>'
        + f'<div class="x-detail-sub">@{_html.escape(username)}</div></div></div>'
        + '<div class="x-dm-body">' + "".join(rows) + "</div>"
        + '<div class="x-dm-input"><span>メッセージを入力</span>'
        + '<span class="ig-input-icons">' + _X_SVG_IMAGE + "</span></div>"
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_dm_list_screen(clock, rows_data, web=False, compact=False):
    """Xのメッセージ一覧風に、複数人からのメッセージを表示する。

    rows_data は (アバター絵文字, 名前, ユーザー名, プレビュー, 時刻, 未読フラグ)。
    """
    rows = []
    for avatar, name, username, preview, time, unread in rows_data:
        cls = "x-dm-list-row unread" if unread else "x-dm-list-row"
        dot = '<span class="x-unread-dot"></span>' if unread else ""
        rows.append(
            f'<div class="{cls}"><span class="x-ava">{avatar}</span><div>'
            '<div class="x-name-row">'
            f'<span class="x-name">{_html.escape(name)}</span>'
            f'<span class="x-handle">@{_html.escape(username)}</span></div>'
            f'<div class="prev">{_html.escape(preview)}</div></div>'
            f'<span class="tm">{time}</span>{dot}</div>'
        )
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + '<div class="x-detail-head"><span class="x-top-ava">🙂</span><div>'
        + '<div class="x-detail-title">メッセージ</div></div></div>'
        + "".join(rows)
        + _x_bottom_nav(badge_msg=True)
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


# ---------- v9: 鍵垢シナリオの選択肢をX風にする（表示のみ） ----------
_LOCKED_CHOICE_CONTEXTS = {
    "start": "post",      # 場面1：投稿前の操作
    "written": "reply",   # 場面2：自分のポストへの返信が来ている場面
    "night": "reply",     # 場面3：返信が来ている場面
    "nextday": "plain",   # 場面2（別ルート）：学校で直接会う場面
    "morning": "dm",      # 場面4：DMで知らされた場面
    "apology": "plain",   # 場面5：直接謝る場面
    "spread": "plain",    # 場面5：拡散していく場面
    "school": "plain",    # 場面6：先生・家の人の場面
}

_X_CHOICE_CSS_COMMON = _IG_CHOICE_CSS_COMMON
_X_CHOICE_CSS_BY_CONTEXT = {
    # 投稿作成の文脈：白地＋グレーの丸枠ボタン（ホバーでXブルー）
    "post": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #0f1419;'
        ' border: 1.5px solid #cfd9de; border-radius: 999px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #1d9bf0; color: #1d9bf0; background-color: #ffffff; }'
    ),
    "plain": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #0f1419;'
        ' border: 1.5px solid #cfd9de; border-radius: 999px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #1d9bf0; color: #1d9bf0; background-color: #ffffff; }'
    ),
    # 返信の文脈：入力欄まわりの候補チップ風ボタン
    "reply": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #eff3f4; color: #0f1419;'
        ' border: 1.5px solid #eff3f4; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' background-color: #e8f5fe; border-color: #1d9bf0; color: #0f1419; }'
    ),
    # DMの文脈：メッセージ入力欄まわりの候補風ボタン
    "dm": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #0f1419;'
        ' border: 1.5px solid #cfd9de; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #1d9bf0; color: #1d9bf0; background-color: #ffffff; }'
    ),
}


def _x_choice_style(context):
    """鍵垢シナリオ画面用に、背景と選択肢ボタンの見た目をX風にするCSSを差し込む。"""
    css = _X_CHOICE_CSS_COMMON + _X_CHOICE_CSS_BY_CONTEXT.get(
        context, _X_CHOICE_CSS_BY_CONTEXT["plain"])
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _x_simple_button_style():
    """結末・「その後」画面の次へ進むボタンを、スマホ枠と同じ幅のX風ボタンにする。"""
    _x_choice_style("post")


def _x_choice_bar(context):
    """選択肢ボタンの上に、場面の文脈に合わせた入力欄風バーを表示する（装飾）。"""
    if context == "post":
        st.markdown(
            '<div class="x-composebar"><span class="x-top-ava">🙂</span>'
            '<span class="ph">いまどうしてる？</span>'
            '<span class="x-postbtn">ポストする</span></div>',
            unsafe_allow_html=True,
        )
    elif context == "reply":
        st.markdown(
            '<div class="x-choicebar"><span>ポストへの返信を入力</span>'
            '<span class="ig-input-icons">' + _X_SVG_IMAGE + "</span></div>",
            unsafe_allow_html=True,
        )
    elif context == "dm":
        st.markdown(
            '<div class="x-choicebar"><span>メッセージを入力</span>'
            '<span class="ig-input-icons">' + _X_SVG_IMAGE + "</span></div>",
            unsafe_allow_html=True,
        )


# ---------- シナリオ2（鍵垢）：SNS投稿＋流出・炎上 ----------
LOCKED_CLOCKS = {
    "start": "22:14",
    "written": "22:16",
    "night": "23:02",
    "nextday": "翌日 08:05",
    "morning": "翌日 07:48",
    "apology": "翌日 12:15",
    "spread": "翌日 17:05",
    "school": "翌々日 09:10",
}


def render_locked_play(node_id, node):
    clock = LOCKED_CLOCKS.get(node_id, "22:14")
    story_box(node["text"])
    st.write("")
    if node_id == "start":
        # 場面1：鍵付きアカウントのプロフィールを、Xのプロフィール画面風に表示する
        x_profile_screen(clock, web=True)
        notify_bar("💬 みくからDMが届いています（未読 1件）")
    elif node_id == "written":
        # 場面2：自分のポストと、フォロワーからの返信をスレッド表示する
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="3", reposts="0", likes="3", locked=True, big=True,
            detail_time="22:14 · フォロワーのみ",
        )
        inner += _x_post_html("🌸", "ゆい", "yui_chan", "22:16",
                              "それはひどいね…大丈夫？")
        inner += _x_post_html("💬", "みく", "miku_chan", "22:18",
                              "何があったか、今度聞くね")
        inner += _x_post_html("⚽", "りく", "riku_55", "22:21",
                              "えっ、何があったの？大丈夫？")
        x_detail_screen(clock, "ポスト", None, inner, web=True)
    elif node_id == "night":
        # 場面3：その夜。フォロワーから他愛のない返信が来ている
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="4", reposts="0", likes="3", locked=True, big=True,
            detail_time="22:14 · フォロワーのみ",
        )
        inner += _x_post_html("🌷", "さくら", "sakura_saku", "22:58",
                              "ねえ、明日の持ち物って体操服だっけ？")
        x_detail_screen(clock, "ポスト", None, inner, web=True)
    elif node_id == "nextday":
        # 場面2（別ルート）：学校で直接会って話す場面（SNS画面は出さない）
        chat_bubble("assistant", "友だち", "🙂", "08:05",
                    "昨日は言いすぎた。ごめん")
    elif node_id == "morning":
        # 場面4：翌朝。みくからのDMで、スクショの流出を知る
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="4", reposts="0", likes="3", locked=True,
        )
        x_home_screen(clock, inner, tabs=False, fab=False, web=True)
        notify_bar("朝、みくからメッセージが届きました（💬 DM 未読 1件）")
        x_dm_screen(
            clock, "みく", "miku_chan", "💬",
            [("other", "ねえ…これ、あなたの投稿じゃない？スクショが、他のクラスの子の"
              "ところにも回ってるみたい💦")],
            attachment=_x_shot_html(
                "（あなたの鍵アカ投稿のスクショ。鍵マークのついた画面が、"
                "そのまま写っています）"),
            time_divider="今日 07:48",
            web=True,
        )
    elif node_id == "apology":
        # 場面5：直接謝りに行く場面＋みくからのDM
        chat_bubble("assistant", "書かれた友だち", "🙂", "12:15",
                    "…直接言いに来てくれたのは、うれしい。でも、正直まだモヤモヤする。"
                    "しばらくは、ちょっと距離を置きたいな")
        x_dm_screen(
            clock, "みく", "miku_chan", "💬",
            [("other", "先生が間に入ってくれるって。あと、学校から家の人にも"
              "連絡が行くみたい…")],
            time_divider="今日 12:40",
            web=True,
        )
    elif node_id == "spread":
        # 場面5：スクショがまとめアカウントに載り、拡散していく場面
        inner = _x_post_html(
            "📷", "まとめアカウント", "matome_ch", "16:58",
            "鍵アカで友達の悪口、めっちゃ書いてて草　スクショ回ってきたけど、鍵の意味なくない？",
            replies="9", reposts="9", likes="12", views="1.2万",
            rt_on=True, attach=_x_shot_html(),
        )
        inner += _x_post_html("👤", "フォロワーの1人", "follower_san", "17:12",
                              "これ面白いね、他のグループにも送っちゃった（笑）")
        inner += _x_post_html("👤", "クラスの子", "classmate_6", "17:22",
                              "これ、うちの学校の話じゃない…？")
        x_home_screen(clock, inner, badge_bell="3", web=True)
        notify_bar("リポストが増えています（🔁 9 → 27）")
        notify_bar("書かれた友だちから、メッセージが届きました")
        x_dm_list_screen(clock, [
            ("🌸", "ゆい", "yui_chan",
             "ねえ、大丈夫…？スクショ、回ってきちゃった。心配で…", "17:05", False),
            ("💬", "みく", "miku_chan",
             "送った人に「消して」って言ったけど、もう何人にも回ってるって…", "17:20", False),
            ("🙂", "書かれた友だち", "tomodachi",
             "ねえ…あの投稿、私のことだよね。鍵アカでも、見えちゃうんだね…", "17:26", True),
        ], web=True)
    elif node_id == "school":
        # 場面6：先生に呼ばれる場面＋家の人からのメッセージ
        chat_bubble("assistant", "先生", "🧑‍🏫", "09:10",
                    "話を聞かせてください。書いた理由も、広がってしまったことも、"
                    "いっしょに整理しましょう")
        notify_bar("学校から、家の人に連絡が行きました")
        x_dm_screen(
            clock, "家の人", "kazoku", "🏠",
            [("other", "学校から聞いたよ。今日はゆっくり話そう")],
            time_divider="今日 18:30",
            web=True,
        )
    # 選択肢ボタン（この後にメイン側で描画される）を、場面の文脈に合わせた
    # X風の見た目にする（ボタン自体とラベルは従来のまま）
    _context = _LOCKED_CHOICE_CONTEXTS.get(node_id, "plain")
    _x_choice_style(_context)
    _x_choice_bar(_context)


def render_locked_ending():
    _x_simple_button_style()
    inner = _x_post_html(
        "📷", "まとめアカウント", "matome_ch", "08:12",
        "例の鍵アカのスクショ、知らない人からも回ってきたｗ　本人、消したつもりらしいけど…",
        replies="47", reposts="58", likes="34", views="5.6万",
        rt_on=True, attach=_x_shot_html(),
    )
    x_home_screen("08:12", inner, tabs=False)
    if ss.ending_node == "end_trap":
        notify_bar("コメントが次々に増えています（💬 3件 → 12件 → 47件 → 96件）")
        inner = _x_post_html("👤", "だれか1", "dareka_1", "08:15",
                             "え、ひどくない？")
        inner += _x_post_html("👤", "だれか2", "dareka_2", "08:19",
                              "鍵アカなら何書いてもいいと思ったの？")
        inner += _x_post_html("👤", "だれか3", "dareka_3", "08:26",
                              "書かれた人の気持ち、考えたことある？")
        inner += _x_post_html("👤", "だれか4", "dareka_4", "08:31",
                              "同じ学校の子らしいよ…")
        inner += _x_post_html(
            "📷", "まとめアカウント", "matome_ch", "09:02",
            "まだコメント増えてて草　スクショってほんと消えないね",
            replies="96", reposts="210", likes="128", views="9.8万",
            rt_on=True)
        x_home_screen("09:02", inner, tabs=False)
    else:  # end_trap_light
        notify_bar("コメントが増えています（💬 3件 → 8件）")
        inner = _x_post_html("👤", "だれか", "dareka_1", "08:15",
                             "消したみたいだけど、スクショは残るよね…")
        x_home_screen("08:15", inner, tabs=False)


# ---------- シナリオ3（ゲーム）：チャットUI ----------
GAME_INTRO = [
    ("other", "やっほー！今日も一緒に遊ぼう！", "16:02"),
    ("me", "いいよ！今日も勝とうね", "16:02"),
    ("other", "ねえねえ、もっと仲良くなりたいな！", "16:03"),
]


import html as _html

# ゲーム内の出来事としてのシステムメッセージ（場面の合間に流れる演出専用）
GAME_SYS_AFTER = {
    "talk1": "⚔ ボス戦に勝利しました！　経験値をゲット",
    "talk2": "🎁 ログインボーナスを受け取りました",
    "talk3": "🎁 アイテム『ほのおの弓』を手に入れた！",
    "talk4": "📅 週末イベントのお知らせが届きました",
    "q3": "🏆 週末大会のエントリー受付が始まりました",
}
# タロウがスタンプを送ってくる場面（演出専用）
GAME_STAMP_AFTER = {"talk2": "👍", "talk3": "🔥"}
# パーティのもう1人「ユウキ⚔」の雑談（演出専用：質問を会話の流れに紛れさせる）
GAME_PARTY_AFTER = {
    "talk1": [("ユウキ⚔", "16:06", "ナイス〜！ぼくの回復、間に合ってよかった")],
    "talk3": [("ユウキ⚔", "16:17", "大剣かっこいいよね。ぼくは杖派だな〜")],
    "q2": [("ユウキ⚔", "16:21", "つぎのエリア、どんなところだろ。楽しみ！")],
    "talk4": [("ユウキ⚔", "16:26", "大会、ぼくも出たいなあ。練習しよ")],
}


def _gl_other(name, time, text, new=False):
    cls = "gl-line gl-new" if new else "gl-line"
    return (f'<div class="{cls}"><span class="gl-time">[{time}]</span> '
            f'<span class="gl-name-other">{_html.escape(name)}</span>'
            f'：{_html.escape(text)}</div>')


def _gl_me(time, text):
    return (f'<div class="gl-line"><span class="gl-time">[{time}]</span> '
            f'<span class="gl-name-me">あなた</span>：{_html.escape(text)}</div>')


def _gl_sys(text):
    return f'<div class="gl-sys">―― {_html.escape(text)} ――</div>'


def _gl_stamp(name, stamp):
    return (f'<div class="gl-line"><span class="gl-name-other">{_html.escape(name)}</span>'
            f' がスタンプを送信しました</div><div class="gl-stamp">{stamp}</div>')


def _fn_other(name, time, text, new=False):
    """フォートナイト風チャット：相手（タロウ／ユウキ）の吹き出し。"""
    name_cls = "fn-name-yuki" if "ユウキ" in name else "fn-name-taro"
    cls = "fn-msg other new" if new else "fn-msg other"
    return (f'<div class="{cls}"><div class="fn-bub">'
            f'<div class="fn-mhead"><span class="{name_cls}">{_html.escape(name)}</span>'
            f'<span class="fn-mtime">{time}</span></div>'
            f'{_html.escape(text)}</div></div>')


def _fn_me(time, text):
    """フォートナイト風チャット：自分の吹き出し（右寄せ・水色）。"""
    return (f'<div class="fn-msg me"><div class="fn-bub">'
            f'<div class="fn-mhead"><span class="fn-name-me">あなた</span>'
            f'<span class="fn-mtime">{time}</span></div>'
            f'{_html.escape(text)}</div></div>')


def _fn_sys(text):
    return f'<div class="fn-sys">―― {_html.escape(text)} ――</div>'


def _fn_stamp(name, stamp):
    return (f'<div class="fn-typing">{_html.escape(name)} がスタンプを送信しました</div>'
            f'<div class="fn-stamp">{stamp}</div>')


def _fn_topbar():
    return ('<div class="fn-topbar"><div class="fn-player">'
            '<span class="fn-ava">🦊</span><span>そら</span>'
            '<span class="fn-lv">Lv.12</span></div>'
            '<div class="fn-chips"><span class="fn-chip">🪙 1,240</span>'
            '<span class="fn-chip">⭐ 350</span><span class="fn-chip">⚙️</span></div></div>')


def _fn_party(status):
    members = [("🦊", "そら", True), ("🎮", "タロウ", False), ("⚔", "ユウキ", False)]
    cards = []
    for ava, name, is_me in members:
        cls = "fn-member me" if is_me else "fn-member"
        label = f"{name}（あなた）" if is_me else name
        cards.append(
            f'<div class="{cls}"><div class="fn-mname">{ava} {label}</div>'
            f'<div class="fn-mstat">{status}</div></div>'
        )
    return '<div class="fn-party">' + "".join(cards) + "</div>"


# マッチ中の「残り人数」風の装飾（場面が進むほど減っていく・演出専用）
FN_REMAINING = {"talk1": 42, "talk2": 35, "q1": 31, "talk3": 28,
                "q2": 24, "talk4": 19, "q3": 15, "q4": 11}


def _fn_frame(mode, log_html, node_id=None):
    """フォートナイト風ゲーム画面の枠。

    mode: "lobby"（ロビー：パーティ一覧＋プレイボタン装飾）
          "match"（マッチ中：ステータスチップ＋チャット）
          "end"  （結末：ロビーに戻った表示＋チャット）
          "after"（その後：チャットのみ）
    """
    parts = ['<div class="fn-frame">', _fn_topbar()]
    if mode == "lobby":
        parts.append(_fn_party("🟢 準備OK"))
        parts.append('<div class="fn-playrow"><span class="fn-playbtn">▶ プレイ</span></div>')
    elif mode == "match":
        remaining = FN_REMAINING.get(node_id, 24)
        parts.append(
            '<div class="fn-modebar"><span class="fn-mode">⚔ マッチ中</span>'
            f'<span class="fn-chip">残り {remaining}人</span>'
            '<span class="fn-chip">⏱ ストーム接近中</span></div>'
        )
        parts.append(_fn_party("🎮 プレイ中"))
    elif mode == "end":
        parts.append(
            '<div class="fn-modebar"><span class="fn-mode lobby">🏠 ロビー</span>'
            '<span class="fn-chip">マッチが終了しました</span></div>'
        )
    parts.append(
        '<div class="fn-chat"><div class="fn-chat-title">💬 パーティーチャット</div>'
        + log_html + "</div>"
    )
    if mode in ("lobby", "match"):
        parts.append(
            '<div class="fn-input"><span>チャットを入力…</span>'
            '<span class="fn-send">送信</span></div>'
        )
    parts.append("</div>")
    return "".join(parts)


def _fn_log_lines(include_current):
    """パーティーチャットの発言列（HTML）を組み立てる。会話内容・順序は従来どおり。"""
    nodes = SCENARIOS["game"]["nodes"]
    by_stage = {}
    for nid, n in nodes.items():
        if n.get("stage"):
            by_stage[n["stage"]] = (nid, n)
    lines = []
    lines.append(_fn_sys("ゲームトークに接続しました"))
    lines.append(_fn_sys("タロウ がパーティに参加しました"))
    lines.append(_fn_sys("ユウキ⚔ がパーティに参加しました"))
    for who, text, t in GAME_INTRO:
        if who == "other":
            lines.append(_fn_other("タロウ🎮", t, text))
        else:
            lines.append(_fn_me(t, text))
    lines.append(_fn_stamp("タロウ🎮", "🎉"))
    lines.append(_fn_other("ユウキ⚔", "16:03", "よろしくね〜！今日は3人で勝とう！"))
    for stage, label in ss.history:
        if stage == nodes["start"]["stage"]:
            continue
        nid, n = by_stage[stage]
        lines.append(_fn_other("タロウ🎮", n["time"], n["ask"]))
        reply = next((c.get("reply", label) for c in n["choices"]
                      if c["label"] == label), label)
        lines.append(_fn_me(n["time"], reply))
        if nid in GAME_SYS_AFTER:
            lines.append(_fn_sys(GAME_SYS_AFTER[nid]))
        if nid in GAME_STAMP_AFTER:
            lines.append(_fn_stamp("タロウ🎮", GAME_STAMP_AFTER[nid]))
        for pname, ptime, ptext in GAME_PARTY_AFTER.get(nid, []):
            lines.append(_fn_other(pname, ptime, ptext))
    if include_current:
        cur = nodes[ss.node]
        if cur.get("ask"):
            lines.append('<div class="fn-typing">タロウ が入力中…</div>')
            lines.append(_fn_other("タロウ🎮", cur["time"], cur["ask"], new=True))
    return lines


def game_bubbles(include_current):
    """フォートナイト風：ロビー／マッチ画面＋パーティーチャットで会話を再現する（v10）。"""
    log_html = "".join(_fn_log_lines(include_current))
    mode = "lobby" if ss.node == "start" else "match"
    st.markdown(_fn_frame(mode, log_html, ss.node), unsafe_allow_html=True)


def render_game_ending():
    """結末画面（ゲーム）：チャットの締め＋現実への切り替わりを示してから本文へ渡す。"""
    _fn_simple_button_style()
    lines = _fn_log_lines(include_current=False)
    lines.append(_fn_sys("マッチが終了しました"))
    lines.append(_fn_sys("ログアウトしました"))
    st.markdown(_fn_frame("end", "".join(lines)), unsafe_allow_html=True)
    st.markdown(
        '<div class="fn-transition">📵 ゲームの画面は、ここまでです'
        '<span class="fn-tr-sub">―― このあと起きたことは、ゲームの中ではなく、'
        '現実の場面です ――</span></div>',
        unsafe_allow_html=True,
    )


def render_game_play(node):
    if ss.node == "start":
        story_box(node["text"])
        st.write("")
        game_bubbles(include_current=False)
        _fn_choice_style("play")
    else:
        game_bubbles(include_current=True)
        st.caption("どう返事する？　下のボタンから選んでね")
        _fn_choice_style("chat")
        _fn_choice_bar()


# ---------- v10: ゲームシナリオの選択肢をフォートナイト風にする（表示のみ） ----------
# 選択肢ボタン自体は従来のStreamlitボタンのまま（ラベル＝ログ記録に使うため不変）。
# ここでは「背景＋ボタン見た目」のCSSと、チャット入力欄風バーの装飾だけを差し込む。
_FN_CHOICE_CSS_COMMON = (
    '[data-testid="stAppViewContainer"] { background-color: rgba(25, 18, 51, 0.05); }'
    '[data-testid="stAppViewContainer"] .stButton > button {'
    ' white-space: normal; height: auto; text-align: left; line-height: 1.5; }'
)
_FN_CHOICE_CSS_BY_CONTEXT = {
    # 導入場面：ロビーの「プレイ」ボタンのような大きな黄色ボタン
    "play": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background: linear-gradient(180deg, #ffe93c, #ffc61a); color: #23233a;'
        ' border: none; border-radius: 6px; font-size: 1.3rem; font-weight: 900;'
        ' font-style: italic; letter-spacing: 0.08em; text-align: center;'
        ' padding: 0.85rem 1.2rem;'
        ' clip-path: polygon(1.2% 0, 100% 0, 98.8% 100%, 0 100%); }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' background: linear-gradient(180deg, #fff06a, #ffd21f); color: #23233a; }'
    ),
    # チャット場面：入力欄まわりのクイック返信チップ風ボタン（角ばった濃紺＋水色枠）
    "chat": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: rgba(13, 10, 34, 0.94); color: #eaf6ff;'
        ' border: 2px solid #37c8f5; border-radius: 6px;'
        ' font-size: 1.12rem; font-weight: 700; padding: 0.6rem 1.1rem;'
        ' clip-path: polygon(0 0, 100% 0, 100% calc(100% - 10px),'
        ' calc(100% - 10px) 100%, 0 100%); }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #ffe93c; color: #ffffff; background-color: #1b1440; }'
    ),
}


def _fn_choice_style(context):
    """ゲームシナリオ画面用に、背景と選択肢ボタンの見た目をフォートナイト風にするCSSを差し込む。"""
    css = _FN_CHOICE_CSS_COMMON + _FN_CHOICE_CSS_BY_CONTEXT.get(
        context, _FN_CHOICE_CSS_BY_CONTEXT["chat"])
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _fn_simple_button_style():
    """結末・「その後」画面の次へ進むボタンを、ゲーム画面風ボタンにする。"""
    _fn_choice_style("chat")


def _fn_choice_bar():
    """選択肢ボタンの上に、チャット入力欄風バーを表示する（装飾）。"""
    st.markdown(
        '<div class="fn-choicebar"><span>💬 タロウへの返事を入力…</span>'
        '<span class="fn-send">送信</span></div>',
        unsafe_allow_html=True,
    )


# ============================================================
# v6：失敗の「その後」場面（結末の後・解説の前に見せる演出専用）
# ・「次へ」で進む直線的な場面列。選択肢は追加しない
# ・ログ記録・結末カテゴリ・解説のタイムラインには一切影響しない
# ============================================================
def _after_head(when):
    st.markdown(f'<div class="after-head">🕐 {when}</div>', unsafe_allow_html=True)


def _game_after_frame(lines):
    """「その後」用のフォートナイト風フレーム（ロビー枠＋チャットのみ）。"""
    log_html = "".join(lines)
    st.markdown(_fn_frame("after", log_html), unsafe_allow_html=True)


# ---------- v8: シナリオ1（写真）「その後」用のInstagram風画面 ----------
def ig_dm_thread_screen(clock, title, sub, head_avatar, messages, time_divider=None):
    """「その後」用：InstagramのDMスレッド画面。

    messages は (アバター絵文字, 送信者名またはNone, 本文, 時刻) のリスト。
    送信者名がある場合（グループ）は、吹き出しの上に名前を小さく表示する。
    末尾には既読表示を付ける。
    """
    rows = []
    if time_divider:
        rows.append(f'<div class="ig-time-divider">{_html.escape(time_divider)}</div>')
    for avatar, name, text, time in messages:
        if name:
            rows.append(f'<div class="ig-dm-sender">{_html.escape(name)}</div>')
        rows.append(
            f'<div class="ig-msg-row"><span class="ig-ava">{avatar}</span>'
            f'<div class="ig-msg">{_html.escape(text)}</div>'
            f'<span class="ig-msg-time">{time}</span></div>'
        )
    rows.append('<div class="ig-read">既読</div>')
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-dm-head"><span class="ig-back">‹</span>'
        + f'<div class="ig-avatar sm plain"><span>{head_avatar}</span></div>'
        + f'<div><div class="ig-username">{_html.escape(title)}</div>'
        + f'<div class="ig-sub">{_html.escape(sub)}</div></div>'
        + '<span class="ig-dm-head-icons">' + _IG_SVG_PHONE + _IG_SVG_VIDEO + '</span></div>'
        + '<div class="ig-dm-body">' + "".join(rows) + "</div>"
        + '<div class="ig-dm-input"><span>メッセージ…</span>'
        + '<span class="ig-input-icons">' + _IG_SVG_MIC + _IG_SVG_IMAGE + _IG_SVG_SMILE + '</span></div>'
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def ig_repost_screen(clock):
    """「その後」用：知らないアカウントが、消したはずの写真を転載している投稿画面。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-topbar"><span class="ig-logo">Instagram</span>'
        + '<span class="ig-top-icons">' + _IG_SVG_PLUS + _IG_SVG_HEART
        + _IG_SVG_SEND + '</span></div>'
        + '<div class="ig-profile"><div class="ig-avatar plain"><span>👤</span></div>'
        + '<div><div class="ig-username">だれかのアカウント</div>'
        + '<div class="ig-sub">公開アカウント</div></div>'
        + '<div class="ig-dots">•••</div></div>'
        + '<div class="ig-photo">' + _ig_station_photo_html() + "</div>"
        + '<div class="ig-actions">' + _IG_SVG_HEART + _IG_SVG_COMMENT + _IG_SVG_SEND
        + '<span class="ig-spacer"></span>' + _IG_SVG_BOOKMARK + "</div>"
        + '<div class="ig-likes">いいね！18件</div>'
        + '<div class="ig-caption"><b>だれかのアカウント</b> '
        + '（あなたが消したはずの写真が、そのまま載っています）</div>'
        + '<div class="ig-caption" style="color:#8a8a8a">コメント6件を見る</div>'
        + '<div class="ig-posttime">19:47</div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def ig_follow_request_screen(clock):
    """「その後」用：知らないアカウントからのフォローリクエスト画面（承認／削除は装飾）。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-back-head"><span class="ig-back">‹</span>'
        + '<span>フォローリクエスト</span></div>'
        + '<div class="ig-follow-row"><span class="ig-ava big">👤</span>'
        + '<div><div class="ig-username">知らないアカウント</div>'
        + '<div class="ig-sub">あなたをフォローしたいようです</div></div>'
        + '<span class="ig-follow-btns"><span class="ig-btn-approve">承認</span>'
        + '<span class="ig-btn-delete">削除</span></span></div>'
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


# ---------- シナリオ1（写真）：罠エンドの「その後」 ----------
def _photo_trap_after_0():  # その日の夜
    _ig_simple_button_style()
    story_box(
        "家に帰って、家の人に全部話しました。\n\n"
        "投稿は消しました。アカウントも、消すことにしました。\n\n"
        "…でも、その前に、こんなものが届いていました。"
    )
    notify_bar("知らないアカウントが、あなたの写真を投稿しています")
    ig_repost_screen("20:12")
    story_box("消したはずの写真は、もう誰かの手に渡っていました。")


def _photo_trap_after_1():  # 次の日（学校）
    story_box(
        "次の日、学校。昼休みになると、友だちが心配そうに声をかけてきました。"
    )
    ig_dm_thread_screen(
        "12:26", "ゆい・りく", "グループ ・ 3人", "🌸",
        [
            ("🌸", "ゆい",
             "ねえ、あの写真…他のクラスの子も見てたよ。"
             "「わくわくランドの近くの子」って言われてた", "12:20"),
            ("⚽", "りく",
             "知らない人が、帰りのバス停で待ってたら会えるかも、とか言ってたらしい。"
             "気をつけてね", "12:24"),
        ],
        time_divider="今日",
    )
    story_box("自分ではもう消した写真のことが、学校の中でも知られていました。")


def _photo_trap_after_2():  # 数日後（帰り道）
    story_box(
        "数日後。学校の帰り道。\n\n"
        "後ろを歩く人の足音が、ずっと同じ距離でついてくる気がしました。\n\n"
        "振り返ると、知らない人が、スマホを見ながら歩いていました。\n\n"
        "気のせいかもしれません。でも、家に着くまで、心臓がドキドキしていました。"
    )
    ig_dm_thread_screen(
        "16:58", "家の人", "家族", "🏠",
        [("🏠", None,
          "しばらくは、帰りは迎えに行くね。何かあったら、すぐ電話して", "16:58")],
        time_divider="今日",
    )


def _photo_trap_after_3():  # 1週間後
    story_box(
        "1週間たちました。\n\n"
        "あの写真は今も、知らないアカウントに残ったままです。"
        "「消してください」と伝えても、返事はありません。\n\n"
        "新しいアカウントを作っても、「あの写真の子」と見られる感じは、消えませんでした。"
    )
    ig_dm_thread_screen(
        "18:10", "ゆい", "yui_chan", "🌸",
        [("🌸", None,
          "ごめんね…わたしが撮った写真で、こんなことになって", "18:10")],
        time_divider="今日",
    )


# ---------- シナリオ1（写真）：間一髪エンドの「その後」（短縮版） ----------
def _photo_caution_after_0():  # その日の夜
    _ig_simple_button_style()
    story_box(
        "ブロックして、家の人に相談しました。\n\n"
        "…でも、その夜。別の知らないアカウントから、フォローリクエストが届きました。"
    )
    notify_bar("知らないアカウントから、フォローリクエストが届いています")
    ig_follow_request_screen("20:05")
    story_box(
        "「わくわくランドの近くの子」ということまでは、もうバレてしまっています。\n\n"
        "家の人と相談して、知らない人からのリクエストは、全部断ることにしました。"
    )


def _photo_caution_after_1():  # 数日後
    story_box(
        "数日たちました。\n\n"
        "バスに乗るたびに、少しドキッとしてしまいます。\n\n"
        "あれから、投稿を見られる範囲は「友だちだけ」に変えました。\n\n"
        "大事にはなりませんでした。でも、「あと少しで、もっと知られていたかも」"
        "という気持ちは残りました。"
    )


# ---------- シナリオ2（鍵垢）：罠エンド（拡散ルート）の「その後」 ----------
def _locked_trap_after_0():  # 数日後（教室）
    _x_simple_button_style()
    story_box(
        "数日後。学校に行くと、教室の空気がいつもと違いました。\n\n"
        "楽しそうに話していた友だちが、あなたが近づくと、ぱっと話をやめました。"
    )
    x_dm_screen(
        "12:18", "ゆい", "yui_chan", "🌸",
        [("other", "ねえ…あの投稿のこと、まだ他のクラスの子が話してたよ。"
          "もう消えた話だと思ってたのに…")],
        time_divider="今日",
    )


def _locked_trap_after_1():  # 1週間後（書かれた本人との関係）
    story_box(
        "1週間たちました。\n\n"
        "書かれた友だちとは、目が合っても、話しかけられなくなりました。\n\n"
        "昼休み。友だちは、別のグループの子たちとごはんを食べるようになりました。\n\n"
        "前は毎日、いっしょに笑っていたのに…。"
    )


def _locked_trap_after_2():  # 2週間後（スクショの再浮上）
    notify_bar("別のグループのチャットに、あのスクショが出てきました")
    x_dm_screen(
        "17:40", "みく", "miku_chan", "💬",
        [("other", "ねえ…他のグループで、あのスクショの話が出てるって。"
          "「これ、前に回ってたやつだ」って言われてるみたい")],
        time_divider="今日",
    )
    story_box(
        "もう消えたと思っていたのに、また出てきました。\n\n"
        "一度出てしまったスクショは、誰のスマホの中で眠っているか、分かりません。"
    )


def _locked_trap_after_3():  # 1か月後
    inner = _x_post_html(
        "📷", "まとめアカウント", "matome_ch", "1か月後",
        "鍵アカで友達の悪口、めっちゃ書いてて草　スクショ回ってきたけど、鍵の意味なくない？",
        replies="96", reposts="210", likes="128", views="9.8万",
        rt_on=True, attach=_x_shot_html(),
    )
    x_home_screen("12:00", inner, tabs=False)
    story_box(
        "1か月たっても、まとめアカウントの投稿は残ったままです。\n\n"
        "検索すると、今でも出てきます。\n\n"
        "書いたのは一瞬でした。でも、消える日は来ませんでした。"
    )


# ---------- シナリオ2（鍵垢）：罠エンド（謝罪ルート）の「その後」 ----------
def _locked_light_after_0():  # 数日後
    _x_simple_button_style()
    story_box(
        "数日たちました。\n\n"
        "友だちは「もういいよ」と言ってくれたけれど、"
        "前みたいに笑って話せる感じではありません。\n\n"
        "昼休み、友だちは別のグループの子たちと過ごすようになりました。"
    )


def _locked_light_after_1():  # 1週間後
    x_dm_screen(
        "17:32", "ゆい", "yui_chan", "🌸",
        [("other", "ねえ…他のグループで、あのスクショの話をしてる子がいたって。"
          "すぐ消えたみたいだけど、まだ持ってる人がいるのかも")],
        time_divider="今日",
    )
    story_box(
        "広がりは止まったはずでした。\n\n"
        "でも、スクショのコピーまでは、止められていませんでした。"
    )


def _locked_light_after_2():  # 2週間後
    story_box(
        "2週間たちました。\n\n"
        "友だちとは、少しずつ話せるようになってきました。\n\n"
        "でも、「誰かのスマホに、あのスクショが残っているかもしれない」"
        "という気持ちは、今も消えません。"
    )


# ---------- シナリオ3（ゲーム）：罠エンドの「その後」 ----------
def _game_trap_after_0():  # その日の夜
    _fn_simple_button_style()
    _game_after_frame([
        _fn_sys("タロウ からダイレクトメッセージが届きました"),
        _fn_other("タロウ🎮", "19:42", "なんで逃げるの？ぼくは、ただ会いたかっただけだよ"),
        _fn_other("タロウ🎮", "19:43", "明日も、あの川沿いの道を通るんでしょ？"),
    ])
    story_box(
        "その日の夜。家に帰って、家の人に全部話しました。\n\n"
        "タロウは、あなたがいつ・どの道を通るかまで、知ってしまっています。\n\n"
        "タロウはブロックして、ゲームもしばらくやめることにしました。"
    )


def _game_trap_after_1():  # 次の日
    _fn_simple_button_style()
    story_box(
        "次の日。学校に行くとき、川沿いの道を避けて、遠回りするようになりました。\n\n"
        "クラスの友だちがゲームの話をしていると、それだけでドキッとしてしまいます。"
    )
    chat_bubble("assistant", "家の人", "🏠", "07:35",
                "しばらくは、帰りは迎えに行くね。何かあったら、すぐ電話して")


def _game_trap_after_2():  # 数日後（ログイン画面）
    _fn_simple_button_style()
    _game_after_frame([
        _fn_sys("ゲームトークに接続しました"),
        _fn_sys("タロウ はブロック中です"),
    ])
    story_box(
        "数日後。ゲームのログイン画面を開きました。\n\n"
        "フレンド一覧には、ブロックしたタロウの名前が残っています。\n\n"
        "タロウのアカウントは、運営の会社に伝えて、使えなくしてもらいました。\n\n"
        "…でも、タロウが知ってしまった情報は、消えません。"
    )


def _game_trap_after_3():  # 1週間後
    _fn_simple_button_style()
    story_box(
        "1週間たちました。\n\n"
        "新しいアカウントを作って、ゲームは再開しました。\n\n"
        "でも、誰かに学校や町のことを聞かれると、答える前に指が止まるようになりました。\n\n"
        "ゲームは、前みたいに楽しめなくなっていました。"
    )


# ---------- シナリオ3（ゲーム）：間一髪エンドの「その後」（短縮版） ----------
def _game_caution_after_0():  # 数日後
    _fn_simple_button_style()
    _game_after_frame([
        _fn_other("タロウ🎮", "16:15", "ねえ、あと1つだけ教えてよ。ね？"),
        _fn_other("タロウ🎮", "16:16", "だめ？そっか…"),
    ])
    story_box(
        "数日たちました。\n\n"
        "タロウは、あれからも、たまに「あと1つだけ」と聞いてきます。\n\n"
        "あの時、もう1つ答えていたら…と思うと、少し怖くなります。\n\n"
        "家の人に話して、タロウとは遊ぶのをやめることにしました。"
    )


AFTERMATH_SCENES = {
    ("photo", "end_trap"): [
        ("その日の夜", _photo_trap_after_0),
        ("次の日（学校）", _photo_trap_after_1),
        ("数日後（帰り道）", _photo_trap_after_2),
        ("1週間後", _photo_trap_after_3),
    ],
    ("photo", "end_caution"): [
        ("その日の夜", _photo_caution_after_0),
        ("数日後", _photo_caution_after_1),
    ],
    ("locked", "end_trap"): [
        ("数日後（教室）", _locked_trap_after_0),
        ("1週間後", _locked_trap_after_1),
        ("2週間後", _locked_trap_after_2),
        ("1か月後", _locked_trap_after_3),
    ],
    ("locked", "end_trap_light"): [
        ("数日後", _locked_light_after_0),
        ("1週間後", _locked_light_after_1),
        ("2週間後", _locked_light_after_2),
    ],
    ("game", "trap"): [
        ("その日の夜", _game_trap_after_0),
        ("次の日", _game_trap_after_1),
        ("数日後", _game_trap_after_2),
        ("1週間後", _game_trap_after_3),
    ],
    ("game", "caution"): [
        ("数日後", _game_caution_after_0),
    ],
}


def get_aftermath_scenes():
    """現在の結末に対応する「その後」場面の一覧を返す（なければ空リスト）。"""
    if ss.scenario == "game":
        key = ("game", ss.outcome)
    else:
        key = (ss.scenario, ss.ending_node)
    return AFTERMATH_SCENES.get(key, [])


# ---------- v12: プレイ画面の全画面化（プレイ中だけ差し込むCSS） ----------
# プレイ中は「スマホ枠の中の小さな画面」ではなく、ブラウザの表示領域
# いっぱいに広げて、本物のアプリを全画面で触っている感覚にする。
# このCSSはプレイ画面の描画時にだけ差し込むので、ID入力・シナリオ選択・
# 結末・「その後」・解説・先生用集計のレイアウトには影響しない。
# セレクタはメイン領域（stMain）配下に限定し、サイドバーには効かせない。
_PLAY_FULLSCREEN_CSS_COMMON = (
    # Streamlit標準のヘッダー／デコレーションを隠す
    'header[data-testid="stHeader"] { display: none !important; }'
    '[data-testid="stDecoration"] { display: none !important; }'
    '[data-testid="stStatusWidget"] { display: none !important; }'
    '[data-testid="stAppDeployButton"] { display: none !important; }'
    '[data-testid="stToolbarActions"] { display: none !important; }'
    '#MainMenu { visibility: hidden !important; }'
    # ツールバー自体は消さない：サイドバーを開くボタンが中にあるため。
    # 透明化して操作だけを通し、開閉ボタンだけを押せる状態で残す
    # （以前はツールバーごと隠していたため、プレイ中にサイドバーを
    # 開く手段がなくなっていた）。
    '[data-testid="stToolbar"] {'
    ' background: transparent !important; box-shadow: none !important;'
    ' pointer-events: none !important; z-index: 1000002 !important; }'
    '[data-testid="stToolbar"] [data-testid="stHeaderLogoContainer"] {'
    ' display: none !important; }'
    '[data-testid="stToolbar"] [data-testid="stExpandSidebarButton"], '
    '[data-testid="stToolbar"] [data-testid="stSidebarCollapsedControl"], '
    '[data-testid="stSidebarCollapsedControl"] {'
    ' pointer-events: auto !important; visibility: visible !important; }'
    # バージョンによっては開閉ボタンがヘッダー内にあるため、その場合だけ
    # ヘッダーを透明で残し、ボタンだけ押せるようにする
    'header[data-testid="stHeader"]:has([data-testid="stExpandSidebarButton"]), '
    'header[data-testid="stHeader"]:has([data-testid="stSidebarCollapsedControl"]) {'
    ' display: block !important; background: transparent !important;'
    ' box-shadow: none !important; pointer-events: none !important;'
    ' z-index: 1000002 !important; }'
    'header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"], '
    'header[data-testid="stHeader"] [data-testid="stSidebarCollapsedControl"] {'
    ' pointer-events: auto !important; }'
    # ページスクロールも滑らかにする
    '[data-testid="stMain"] { scroll-behavior: smooth; }'
    # メイン領域の最大幅と余白を無くし、表示領域いっぱいに広げる
    '[data-testid="stMain"] .block-container, '
    '[data-testid="stMainBlockContainer"] {'
    ' max-width: 100% !important; padding: 0 !important; }'
)
_PLAY_FULLSCREEN_CSS_BY_KIND = {
    # 写真シナリオ（IGコンポーネント）：iframe自体を画面全体に固定表示する。
    # プレイ中はタイトル・ID表示も隠れる（物語は枠の中で完結する）。
    "photo_component": (
        'iframe[data-testid="stCustomComponentV1"] {'
        ' position: fixed !important; inset: 0 !important;'
        ' width: 100% !important; height: 100vh !important; height: 100dvh !important;'
        ' border: none !important; background-color: #ffffff; z-index: 1000000; }'
        # 開いたサイドバーが固定表示のコンポーネントに覆われないようにする
        '[data-testid="stSidebar"] { z-index: 1000001 !important; }'
    ),
    # 写真シナリオ（従来描画フォールバック）：Instagram風フレームを全幅にする
    "photo": (
        '[data-testid="stMain"] .ig-phone {'
        ' max-width: none !important; margin: 0 !important; border: none !important;'
        ' border-radius: 0 !important; box-shadow: none !important; }'
        '[data-testid="stMain"] .ig-choicebar, '
        '[data-testid="stMain"] .ig-sharebar { max-width: none !important; }'
        '[data-testid="stAppViewContainer"] [data-testid="stMain"] .stButton {'
        ' max-width: none !important; }'
        # 広い幅ではWeb版レイアウトの中央列の幅に戻す（メインCSSより優先）
        '@media (min-width: 1024px) {'
        ' [data-testid="stMain"] .igw .ig-phone {'
        ' max-width: 630px !important;'
        ' border-left: 1px solid #dbdbdb !important;'
        ' border-right: 1px solid #dbdbdb !important; } }'
    ),
    # 鍵垢シナリオ：X風フレームを全幅にする（場面によってフレームが
    # 縦に複数並ぶため、高さは自然なままにする）
    "locked": (
        '[data-testid="stMain"] .x-phone {'
        ' max-width: none !important; margin: 0 !important; border: none !important;'
        ' border-radius: 0 !important; box-shadow: none !important; }'
        '[data-testid="stMain"] .x-composebar, '
        '[data-testid="stMain"] .x-choicebar { max-width: none !important; }'
        '[data-testid="stAppViewContainer"] [data-testid="stMain"] .stButton {'
        ' max-width: none !important; }'
        # 広い幅ではWeb版レイアウトの中央列（タイムライン）の幅に戻す
        '@media (min-width: 1000px) {'
        ' [data-testid="stMain"] .x-web .x-phone {'
        ' max-width: 600px !important;'
        ' border-left: 1px solid #eff3f4 !important;'
        ' border-right: 1px solid #eff3f4 !important; } }'
    ),
    # ゲームシナリオ：フォートナイト風フレームを全幅にし、高さも画面を活かす
    "game": (
        '[data-testid="stMain"] .fn-frame {'
        ' margin: 0 !important; border: none !important; border-radius: 0 !important;'
        ' box-shadow: none !important; min-height: 68dvh; }'
    ),
}


def _play_fullscreen_css(kind):
    """プレイ画面専用の全画面化CSSを差し込む（プレイ中のみ有効）。"""
    css = _PLAY_FULLSCREEN_CSS_COMMON + _PLAY_FULLSCREEN_CSS_BY_KIND.get(kind, "")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _scroll_parent_to_top_once(marker):
    """画面に入った瞬間だけ、親ページを一番上までスクロールさせる。

    marker（画面名＋シナリオ＋試行回数）が前回と変わったときだけ
    小さなJSを差し込む。同じ画面での再描画（解説の折りたたみ開閉など）
    では発火しないので、読み進めている途中で先頭に戻されることはない。
    """
    if ss.get("_scrolled_marker") == marker:
        return
    ss["_scrolled_marker"] = marker
    # 以前は 0/60/300ms の3回だけ先頭に戻していたが、物語スタイルの解説で
    # ページが重くなり、Streamlit側の描画確定（スクロール位置の復元）が
    # それより後に起きると、戻した位置が上書きされて途中から開いて
    # しまった。そのため、描画が落ち着くまでの約2.4秒間、間隔を空けて
    # 繰り返し先頭に戻す。あわせてスクロールアンカリングを無効化し、
    # ユーザーが自分でスクロールし始めたら、それ以上は引き戻さない。
    _components.html(
        "<script>"
        "(function(){"
        "var p=window.parent;if(!p)return;"
        "var d=p.document;"
        "try{"
        "if(d&&!d.getElementById('muse-anchor-fix')){"
        "var st=d.createElement('style');st.id='muse-anchor-fix';"
        "st.textContent=\"[data-testid='stMain'],"
        "[data-testid='stAppViewContainer']{overflow-anchor:none !important;}\";"
        "d.head.appendChild(st);}"
        "}catch(e){}"
        "var stopped=false;"
        "function stop(){stopped=true;}"
        "try{"
        "p.addEventListener('wheel',stop,{passive:true,once:true});"
        "p.addEventListener('touchmove',stop,{passive:true,once:true});"
        "p.addEventListener('keydown',stop,{once:true});"
        "}catch(e){}"
        "function t(){"
        "if(stopped)return;"
        "try{"
        "p.scrollTo(0,0);"
        "if(d){"
        "if(d.documentElement)d.documentElement.scrollTop=0;"
        "if(d.body)d.body.scrollTop=0;"
        "var sels=['[data-testid=\"stMain\"]',"
        "'[data-testid=\"stAppViewContainer\"]','section.main'];"
        "for(var i=0;i<sels.length;i++){"
        "var el=d.querySelector(sels[i]);if(el)el.scrollTop=0;}"
        "}"
        "}catch(e){}}"
        "t();"
        "var times=[60,150,300,500,800,1200,1800,2400];"
        "for(var i=0;i<times.length;i++)setTimeout(t,times[i]);"
        "})();"
        "</script>",
        height=0,
    )


def _fit_photo_iframe_to_sidebar():
    """写真シナリオのプレイ中、コンポーネントiframeの表示位置を調整する。

    全画面化CSSでiframeを画面全体に固定表示しているが、開いたサイドバー
    （z-indexでiframeより手前）があると、iframe左端のInstagram Web版
    ナビ列（245px）がサイドバー（約336px）の裏に隠れて見えなくなって
    いた。そのため、サイドバーが開いている間だけiframeをサイドバーの
    右端から始まるようずらし、ナビ列が見える状態にする。サイドバーの
    開閉やリサイズには、親ページ側に残したタイマーで追従する。
    狭い画面（スマホ）ではサイドバーは一時的な重なり表示なのでずらさない。
    """
    _components.html(
        "<script>"
        "(function(){"
        "var p=window.parent;if(!p)return;"
        "var d=p.document;"
        "function fit(){"
        "try{"
        "var ifr=d.querySelector('iframe[data-testid=\"stCustomComponentV1\"]');"
        "if(!ifr)return;"
        "var off=0;"
        "if(p.innerWidth>=768){"
        "var sb=d.querySelector('[data-testid=\"stSidebar\"]');"
        "if(sb){"
        "var r=sb.getBoundingClientRect();"
        "if(r.width>0&&r.right>0&&r.width<p.innerWidth*0.5){"
        "off=Math.round(r.right);"
        "}"
        "}"
        "}"
        "ifr.style.setProperty('left',off+'px','important');"
        "ifr.style.setProperty('width','calc(100% - '+off+'px)','important');"
        "}catch(e){}"
        "}"
        "fit();"
        "try{"
        "if(p.__museIgFitTimer)p.clearInterval(p.__museIgFitTimer);"
        "p.__museIgFitTimer=p.setInterval(fit,400);"
        "p.addEventListener('resize',fit);"
        "}catch(e){}"
        "})();"
        "</script>",
        height=0,
    )


# ============================================================
# 表示用ラベル（子ども向けの呼び方）と先生用ダッシュボード
#   ログCSVに記録される結末ラベル文字列（「罠にかかった」等）は
#   測定データなので一切変えず、画面表示のときだけ読み替える。
# ============================================================
OUTCOME_DISPLAY = {
    "trap": "アウト",
    "caution": "間一髪",
    "safe": "セーフ（回避）",
}


def outcome_display_label(outcome):
    """内部の outcome（trap/caution/safe）を、子ども向けの表示名に読み替える。"""
    return OUTCOME_DISPLAY.get(outcome, "")


def outcome_from_log_label(label):
    """ログCSVの結末ラベル文字列から、内部の outcome カテゴリに戻す（集計用）。

    ログの文字列そのものは変えず、集計のときだけ対応付ける。
    シナリオ3の間一髪は「回避できた（1つだけ答えた）」と記録されるため、
    その文字列も間一髪として数える。
    """
    s = str(label)
    if s.startswith("罠にかかった"):
        return "trap"
    if s.startswith("間一髪"):
        return "caution"
    if s == "回避できた（1つだけ答えた）":
        return "caution"
    if s.startswith("回避できた"):
        return "safe"
    return None


def _can_view_teacher_summary(user_id):
    """先生用集計を表示してよいIDか（本人用0601 と 先生用ID帯9001〜9010）。"""
    s = str(user_id).strip()
    if s == "0601":
        return True
    return s.isdigit() and 9001 <= int(s) <= 9010


def _outcome_pie_figure(counts, colors):
    """結末の内訳の円グラフ（matplotlib）。使えない環境では None を返す。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
    except Exception:
        return None
    # 日本語ラベルが文字化けしないよう、同梱の日本語フォント
    # （Noto Sans CJK JP のサブセット）を優先して使う。無い環境では、
    # インストール済みの日本語フォントから探す。
    try:
        _bundled_font = os.path.join(
            BASE_DIR, "assets", "fonts", "NotoSansCJKJP-subset.otf")
        if os.path.exists(_bundled_font):
            font_manager.fontManager.addfont(_bundled_font)
            matplotlib.rcParams["font.family"] = "Noto Sans CJK JP"
        else:
            available = {f.name for f in font_manager.fontManager.ttflist}
            for cand in ("Noto Sans CJK JP", "Noto Sans JP", "IPAexGothic",
                         "IPAGothic", "TakaoGothic"):
                if cand in available:
                    matplotlib.rcParams["font.family"] = cand
                    break
    except Exception:
        pass
    labels, sizes, cols = [], [], []
    for oc in ("trap", "caution", "safe"):
        if counts[oc] > 0:
            labels.append(outcome_display_label(oc))
            sizes.append(counts[oc])
            cols.append(colors[oc])
    fig, ax = plt.subplots(figsize=(3.2, 3.2))
    ax.pie(sizes, labels=labels, colors=cols, autopct="%1.0f%%",
           pctdistance=0.75, startangle=90, counterclock=False,
           textprops={"fontsize": 11})
    ax.set(aspect="equal")
    fig.tight_layout()
    return fig


def render_teacher_dashboard(first):
    """先生用ダッシュボード：シナリオごとの結末の内訳（円グラフ＋表）。

    初回（1回目）の試行のみ・クラス全体の集計のみ（個人が特定できる
    形にはしない）。この関数が呼ばれるたび（＝ページを開くたび）に、
    その時点までのログで集計し直す。
    """
    import pandas as pd

    fin = first[first["場面/段階"] == "結末"]
    st.subheader("結末の内訳（初回のみ）")
    st.caption("ページを開くたびに、その時点までの記録で集計し直しています。")
    if fin.empty:
        st.write("まだ記録がありません。")
        return
    colors = {"trap": "#dc2626", "caution": "#d97706", "safe": "#128a5c"}
    for sid, sc in SCENARIOS.items():
        sub = fin[fin["シナリオID"] == sid]
        st.markdown(f"**{sc['title']}**")
        if sub.empty:
            st.write("まだ記録がありません。")
            continue
        counts = {"trap": 0, "caution": 0, "safe": 0}
        for label in sub["選択内容"]:
            oc = outcome_from_log_label(label)
            if oc in counts:
                counts[oc] += 1
        total = sum(counts.values())
        if total == 0:
            st.write("まだ記録がありません。")
            continue
        rows = [{
            "結末": outcome_display_label(oc),
            "人数": counts[oc],
            "割合": f"{counts[oc] / total * 100:.0f}%",
        } for oc in ("trap", "caution", "safe")]
        col_chart, col_table = st.columns(2)
        with col_chart:
            fig = _outcome_pie_figure(counts, colors)
            if fig is not None:
                st.pyplot(fig)
            else:
                st.caption("（グラフを表示できない環境です。右の表をご覧ください）")
        with col_table:
            st.dataframe(pd.DataFrame(rows), use_container_width=True,
                         hide_index=True)


# ============================================================
# 画面1：ID入力
# ============================================================
if ss.screen == "id":
    st.title("被害疑似体験シミュレーター")
    st.markdown(
        '<div class="story">これから、ネットで起こるかもしれない出来事を、'
        "物語の中で体験してもらいます。\n"
        "いつも通りの気持ちで選んでください。</div>",
        unsafe_allow_html=True,
    )
    st.write("")
    user_id = st.text_input("IDカードの番号を入力してください（名前は入力しないでください）")
    if st.button("はじめる", use_container_width=True):
        if user_id.strip() == "":
            st.warning("IDカードの番号を入力してください。")
        else:
            ss.user_id = user_id.strip()
            ss.screen = "select"
            st.rerun()

# ============================================================
# 画面2：シナリオ選択＋集計
# ============================================================
elif ss.screen == "select":
    st.title("シナリオを選んでください")
    st.write(f"あなたのID： {ss.user_id}")
    _id_class = classify_id(ss.user_id)
    if _id_class and _id_class[2]:
        st.info(_id_class[2])
    elif _id_class is None:
        st.caption("※番号がちがうかもしれません。IDカードの番号をもう一度見てください。")
    for sid, sc in SCENARIOS.items():
        done = count_finished_attempts(ss.user_id, sid)
        label = sc["title"] + (f"（挑戦ずみ：{done}回）" if done else "")
        if st.button(label, key=f"sel_{sid}", use_container_width=True):
            start_scenario(sid)
            st.rerun()
        st.caption(sc["desc"])
    st.write("")
    if st.button("IDを入力し直す", use_container_width=True):
        ss.screen = "id"
        st.rerun()

    # ---------- 簡易集計（初回のみ対象） ----------
    if _can_view_teacher_summary(ss.user_id):  # 先生用集計は本人用ID（0601）と先生用ID（9001〜9010）のときだけ表示
        with st.expander("集計を見る（先生用）"):
            if not os.path.exists(LOG_FILE):
                st.write("まだ記録がありません。")
            else:
                import pandas as pd

                df = pd.read_csv(LOG_FILE, encoding="utf-8-sig", dtype=str).fillna("")
                first = df[df["試行回数"].str.contains("初回")]
                if first.empty:
                    st.write("まだ初回の記録がありません。")
                else:
                    st.subheader("シナリオごとの引っかかり率（初回のみ）")
                    rows = []
                    fin = first[first["場面/段階"] == "結末"]
                    for sid, sc in SCENARIOS.items():
                        sub = fin[fin["シナリオID"] == sid]
                        total = len(sub)
                        trapped = int((sub["罠にかかったか"] == "はい").sum())
                        rows.append({
                            "シナリオ": sc["title"],
                            "体験した人数": total,
                            "罠にかかった人数": trapped,
                            "引っかかり率": f"{trapped / total * 100:.0f}%" if total else "―",
                        })
                    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

                    st.subheader("場面（罠）ごとの引っかかり率（初回のみ）")
                    rows = []
                    acts = first[first["場面/段階"] != "結末"]
                    for (sid, stage), sub in acts.groupby(["シナリオID", "場面/段階"], sort=False):
                        total = len(sub)
                        trapped = int((sub["罠にかかったか"] == "はい").sum())
                        rows.append({
                            "シナリオ": SCENARIOS[sid]["title"],
                            "場面/段階": stage,
                            "選んだ人数": total,
                            "危険な選択をした人数": trapped,
                            "割合": f"{trapped / total * 100:.0f}%" if total else "―",
                        })
                    if rows:
                        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
                    else:
                        st.write("まだ場面ごとの記録がありません。")

                    # ---------- 結末の内訳ダッシュボード（円グラフ＋表） ----------
                    render_teacher_dashboard(first)

# ============================================================
# 画面3：物語を進める
# ============================================================
elif ss.screen == "play":
    sc = SCENARIOS[ss.scenario]
    node = sc["nodes"][ss.node]
    _component_handled = False
    if ss.scenario == "photo":
        # 写真シナリオは、物語も選択もスマホ枠の中で完結させる専用
        # コンポーネントで描画する（使えない場合は従来描画に戻す）。
        # v12: プレイ中はタイトル・ID表示を出さず、コンポーネントを
        # ブラウザ画面いっぱいに広げる（全画面化CSSはプレイ中のみ有効）
        if USE_IG_PHOTO_COMPONENT and _IG_PHOTO_COMPONENT is not None:
            _play_fullscreen_css("photo_component")
            _fit_photo_iframe_to_sidebar()
            _component_handled = render_photo_play_component(ss.node, node)
        if not _component_handled:
            _play_fullscreen_css("photo")
            render_photo_play(ss.node, node)
    elif ss.scenario == "locked":
        st.title(sc["title"])
        st.caption(f"ID：{ss.user_id}　／　{ss.attempt}回目の挑戦"
                   + ("（初回）" if ss.attempt == 1 else ""))
        # v12: X風フレームをメイン領域いっぱいに広げる（プレイ中のみ）
        _play_fullscreen_css("locked")
        render_locked_play(ss.node, node)
    elif ss.scenario == "game":
        st.title(sc["title"])
        st.caption(f"ID：{ss.user_id}　／　{ss.attempt}回目の挑戦"
                   + ("（初回）" if ss.attempt == 1 else ""))
        # v12: フォートナイト風フレームをメイン領域いっぱいに広げる（プレイ中のみ）
        _play_fullscreen_css("game")
        render_game_play(node)
    else:
        st.title(sc["title"])
        st.caption(f"ID：{ss.user_id}　／　{ss.attempt}回目の挑戦"
                   + ("（初回）" if ss.attempt == 1 else ""))
        story_box(node["text"])
    if not _component_handled:
        st.write("")
        for i, choice in enumerate(node["choices"]):
            if st.button(choice["label"], key=f"ch_{ss.node}_{i}", use_container_width=True):
                choose(choice)
        if ss.node_path:
            st.write("")
            if st.button("← 前の場面に戻る", key=f"back_{ss.node}",
                         use_container_width=True):
                go_back_one_scene()

# ============================================================
# 画面4：結末
# ============================================================
elif ss.screen == "ending":
    sc = SCENARIOS[ss.scenario]
    st.title(sc["title"])
    if ss.scenario == "game":
        render_game_ending()
    elif ss.scenario == "photo":
        render_photo_ending()
    elif ss.scenario == "locked" and ss.ending_node in ("end_trap", "end_trap_light"):
        render_locked_ending()
    # 結末画面では判定（罠にかかった／間一髪／回避できた）や危険度を
    # 明かさず、物語の結末そのものだけを見せる。何が起きていたかは、
    # 解説画面の冒頭で後から明かす（普段通りの行動をしてもらう設計に
    # 合わせ、子どもに「引っかかった」と先に教えないため）。
    # ※ログに記録される結末ラベル・罠フラグ・内部の outcome 判定は不変。
    st.markdown(f'<div class="story">{ss.ending_text}</div>', unsafe_allow_html=True)
    st.write("")
    st.info("物語の中では、この結末は取り消せません。でも大丈夫。これは練習です。"
            "次は「解説」を見て、どうすればよかったか確認しましょう。")
    if get_aftermath_scenes():
        if st.button("その後を見る", use_container_width=True):
            ss.aftermath_step = 0
            ss.screen = "aftermath"
            st.rerun()
    elif st.button("解説を見る", use_container_width=True):
        ss.screen = "explain"
        st.rerun()

# ============================================================
# 画面4.5：失敗の「その後」（v6・演出専用、記録には影響しない）
# ============================================================
elif ss.screen == "aftermath":
    sc = SCENARIOS[ss.scenario]
    st.title(sc["title"])
    st.subheader("その後…")
    scenes = get_aftermath_scenes()
    step = min(ss.aftermath_step, len(scenes) - 1) if scenes else 0
    for i in range(step + 1):
        when, render_fn = scenes[i]
        _after_head(when)
        render_fn()
        st.write("")
    if scenes and step < len(scenes) - 1:
        if st.button("次へ", use_container_width=True):
            ss.aftermath_step = step + 1
            st.rerun()
    else:
        if st.button("解説を見る", use_container_width=True):
            ss.screen = "explain"
            st.rerun()

# ============================================================
# 画面5：解説＋リトライ
# ============================================================
elif ss.screen == "explain":
    # 解説画面に入った直後は一番上から表示する（下へ読み進める前提）
    _scroll_parent_to_top_once(("explain", ss.scenario, ss.attempt))
    sc = SCENARIOS[ss.scenario]
    st.title("解説")
    st.info("これは「油断に気づく」ための練習です。アウトになったとしても、"
            "責めるためのものではありません。本番で失敗しないために、"
            "ここで気づくことが大事です。")
    # 結末画面では明かさなかった結果を、ここで初めて伝える
    tps = applied_turning_points()
    _explain_intro(tps)

    # ---- あなたの選んだ道（タイムライン＋危険度ゲージ） ----
    st.subheader("あなたの選んだ道")
    render_timeline()

    # ---- 情報の組み合わせ図 ----
    if ss.scenario == "game":
        st.write("")
        st.subheader("集まった情報の組み合わせ")
        render_game_combo()
    elif ss.scenario == "photo" and ss.ending_node in ("end_trap", "end_caution"):
        st.write("")
        st.subheader("情報の組み合わせ")
        render_photo_combo()

    # ---- 分かれ目だった場面 ----
    st.write("")
    st.subheader("分かれ目だった場面")
    if EXPLAIN_STORY_STYLE:
        # v13：場面を各シナリオの画面で再現し、注釈吹き出しで振り返る
        render_explain_turning_points_story(tps)
    elif tps:
        if ss.scenario == "photo":
            st.image(PHOTO_ZOOM_IMG,
                     caption="写真を拡大すると…カップに書かれた「わくわくランド」の文字がはっきり読めてしまいます",
                     use_container_width=True)
        for tp in tps:
            st.markdown(
                f'<div class="tp-card"><div class="tp-title">★ {tp["title"]}</div>'
                f'何が起きたか： {tp["what"]}<br>'
                f'どうすればよかったか： {tp["better"]}</div>',
                unsafe_allow_html=True,
            )
            if tp.get("alt"):
                with st.expander("👀 別の選び方をしていたら…"):
                    st.write(tp["alt"])
    else:
        st.write("今回の道では、大きな分かれ目はありませんでした。"
                 "その慎重さが、あなたを守りました。")

    # ---- 本当の世界だったら ----
    st.subheader("本当の世界だったら")
    if EXPLAIN_STORY_STYLE:
        # v13：各シナリオの画面の中で、吹き出しの連なりとして見せる
        render_explain_real_world_story(sc)
    else:
        story_box(sc["real_world"])

    # ---- まとめカード（詳細な解説文は折りたたみに圧縮） ----
    st.write("")
    points = "".join(
        f'<div class="sc-item">✅ {_html.escape(p)}</div>'
        for p in sc["summary_points"]
    )
    st.markdown(
        '<div class="summary-card"><div class="sc-title">📌 今日のまとめ</div>'
        f'{points}</div>',
        unsafe_allow_html=True,
    )
    with st.expander("くわしい解説を読む"):
        st.markdown(f'<div class="story">{sc["explanation"]}</div>',
                    unsafe_allow_html=True)

    st.write("")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("もう一度挑戦する", use_container_width=True):
            start_scenario(ss.scenario)  # 完了回数が増えているので試行回数も増える
            st.rerun()
    with col2:
        if st.button("シナリオ選択に戻る", use_container_width=True):
            ss.screen = "select"
            st.rerun()
