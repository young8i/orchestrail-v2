import json
import re


class DeterministicExecutor:
    def execute_plan(self, c):
        return dict(
            plan_summary=c["goal"] + ("\n重拟依据：" + c["reason"] if c["reason"] else ""),
            repo_changes=[dict(repo_key=k, summary=k) for k in c["repos"]],
            testcases=[
                dict(
                    id=a["id"],
                    ac_id=a["id"],
                    title=a["title"],
                    steps=[a["title"]],
                    expected_result=a["expected"],
                )
                for a in c["criteria"]
            ],
        )

    def execute_coding(self, c):
        if c.get("workspace_kind") == "REAL_GIT":
            # The offline port can stage a manual handover only.
            return {"files": []}
        patches = []
        for k, f in c["files"].items():
            data = f["content"]
            if c["phase"] == "FIX":
                if k == "shop-web":
                    data = re.sub(
                        r"<output>[^<]*</output>",
                        "<output>paid</output>",
                        data,
                        count=1,
                    )
                else:
                    data = re.sub(r'("status"\s*:\s*)"[^"]*"', r'\1"paid"', data, count=1)
                if c["page"] and data == f["content"]:
                    page = c["page"]
                    if k == "order-api":
                        order = json.loads(data)
                        order[f"page_{page}"] = {"status": "paid"}
                        data = json.dumps(order) + "\n"
                    else:
                        data += f'<section data-page="{page}">paid</section>'
            else:
                data = data.replace("pending", "paid")
            if data != f["content"]:
                patches.append(dict(repo_key=k, path=f["path"], content=data))
        return dict(files=patches)

    def execute_review(self, c):
        issues = [
            dict(repo_key=k, title="需核对额外改动", detail="发现未完成标记或新增文件")
            for k, diff in c["diffs"].items()
            if any(marker in diff for marker in ("TODO", "FIXME", "new file mode"))
        ]
        return dict(
            verdict="CHANGES_REQUESTED" if issues else "PASS",
            blocking_issues=issues,
            advisory_notes=[],
            reviewed_commits_map=c["report"]["tested_commits_map"],
            covers_manual_changes=True,
            objection_resolutions=[
                dict(id=i["id"], status="UPHELD" if issues else "OVERTURNED")
                for i in c["objections"]
            ],
        )
