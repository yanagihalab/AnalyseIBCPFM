# import pandas as pd
# import json

# # 入力ファイルと出力ファイルの指定
# INPUT_FILE = "output/pfm_memo_details.csv"
# OUTPUT_FILE = "output/pfm_memo_hops_expanded.csv"

# # データ読み込み
# df = pd.read_csv(INPUT_FILE)

# # 各memo_jsonから hopごとの channel/receiver 抽出
# def extract_hops(memo_str):
#     try:
#         memo = json.loads(memo_str)
#         hops = []
#         current = memo.get("forward", {})
#         while current:
#             hops.append({
#                 "channel": current.get("channel"),
#                 "receiver": current.get("receiver")
#             })
#             current = current.get("next")
#         return hops
#     except Exception:
#         return []

# # hop情報を展開
# df["hops"] = df["memo_json"].apply(extract_hops)

# # hop別の列に分解（最大5hop想定）
# for i in range(5):
#     df[f"hop{i+1}_channel"] = df["hops"].apply(lambda x: x[i]["channel"] if len(x) > i else None)
#     df[f"hop{i+1}_receiver"] = df["hops"].apply(lambda x: x[i]["receiver"] if len(x) > i else None)

# # 中間列削除しCSV出力
# df.drop(columns=["hops"], inplace=True)
# df.to_csv(OUTPUT_FILE, index=False)
# print(f"[✓] PFMメモ構造を展開したファイルを保存しました: {OUTPUT_FILE}")

# # === hop数の統計出力 ===
# df["hop_count"] = df[[col for col in df.columns if col.startswith("hop") and col.endswith("_channel")]].notnull().sum(axis=1)
# df_hop_stat = df["hop_count"].value_counts().sort_index().reset_index()
# df_hop_stat.columns = ["hop_count", "count"]
# df_hop_stat.to_csv("output/pfm_memo_hop_count_summary.csv", index=False)
# print(f"[✓] hop数ごとの利用件数を保存しました: output/pfm_memo_hop_count_summary.csv")

# import pandas as pd

# df = df[df["memo_json"].notnull()]
# df = df[df["memo_json"].astype(str).str.contains('"next"')]
# print(df.shape)
import pandas as pd
import json

df = pd.read_csv("output/pfm_memo_details.csv")

def count_hops(memo_str):
    try:
        memo = json.loads(memo_str)
        count = 1 if "forward" in memo else 0
        current = memo.get("forward", {})
        while "next" in current:
            count += 1
            current = current["next"]
        return count
    except Exception:
        return 0

df["hop_count"] = df["memo_json"].apply(count_hops)
summary = df["hop_count"].value_counts().sort_index().reset_index()
summary.columns = ["hop_count", "count"]
summary.to_csv("output/pfm_memo_hop_count_summary.csv", index=False)

print("[✓] hop数ごとの利用件数を保存しました: output/pfm_memo_hop_count_summary.csv")
