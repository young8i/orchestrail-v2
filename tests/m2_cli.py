"""Compile a local executable fixture so sandbox-exec runs the same fixed CLI protocol."""

import json
import hashlib
import os
import subprocess


def literal(value):
    return json.dumps(json.dumps(value, separators=(",", ":")))


def install(root, repo, org, owner):
    import engineer197 as launcher

    base = root / "model-m2" / org / owner / "data/engineer"
    for folder in (*reversed(base.parents[:4]), base):
        folder.mkdir(mode=0o700)
    (base / "auth.json").write_text("{}")
    (base / "auth.json").chmod(0o600)
    config = dict(
        launcher.POLICY,
        provider={
            "engineer": dict(
                options=dict(baseURL="https://" + launcher.OFFICIAL),
                models={"text-model": {}},
            )
        },
    )
    role = dict(
        options=dict(max_tokens=4096),
        steps=1,
        tools={},
        model=dict(providerID="engineer", modelID="text-model"),
        permission=[
            dict(action="deny", permission=key, pattern=value)
            for key, value in (
                ("*", "*"),
                ("external_directory", "*"),
                ("external_directory", "%s/engineer/tool-output/*"),
            )
        ],
    )
    catalog = dict(
        id="text-model",
        providerID="engineer",
        status="active",
        api=dict(id="text-model", npm="@ai-sdk/openai-compatible"),
    )
    plan = dict(
        plan_summary="Change files",
        repo_changes=[dict(repo_key=repo, summary="Files")],
        testcases=[
            dict(
                id="TC1",
                ac_id="A1",
                title="Check",
                steps=["Run"],
                expected_result="Verified",
            )
        ],
    )
    files = [
        dict(repo_key=repo, path=path, operation=op, content=value)
        for path, op, value in (
            ("a.txt", "MODIFY", "updated"),
            ("before.txt", "DELETE", None),
            ("after.txt", "CREATE", "added"),
        )
    ]
    review = dict(
        verdict="PASS",
        reviewed_commits_map={repo: "X" * 40},
        covers_manual_changes=True,
        blocking_issues=[],
        advisory_notes=[],
        objection_resolutions=[],
    )
    source = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static char data[524290];
static void event(const char *type, const char *part, const char *fields, unsigned int sid) {
    printf("{\"type\":\"%s\",\"sessionID\":\"s%u\",\"part\":{\"type\":\"%s\","
           "\"messageID\":\"m\",\"sessionID\":\"s%u\"%s}}\n", type,sid,part,sid,fields);
}
int main(int argc, char **argv) {
    if(argc < 2 || getenv("ORCHESTRAIL_DATABASE_URL") || getenv("CLEAN_SECRET_KEY") ||
       getenv("ORCHESTRAIL_OIDC_ISSUER") || getenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR") ||
       getenv("ORCHESTRAIL_NODE_TRUST_FILE") || !getenv("ENGINEER_DISABLE_MEMORY")) return 9;
    if(!strcmp(argv[1],"auth")) { puts("{\"loggedIn\":true}"); return 0; }
    if(!strcmp(argv[1],"debug")) {
        if(!strcmp(argv[2],"config")) puts(CONFIG_DATA);
        else printf(ROLE_DATA, getenv("XDG_DATA_HOME"));
        return 0;
    }
    if(!strcmp(argv[1],"models")) { puts("engineer/text-model\n" CATALOG_DATA); return 0; }
    if(argc < 11 || strcmp(argv[1],"run") || strcmp(argv[3],"engineer/text-model") ||
       strcmp(argv[4],"--agent") || strcmp(argv[8],"--no-chrome")) return 10;
    if(!fread(data,1,sizeof(data)-1,stdin)) return 11;
    if(!strstr(data,"REAL_GIT") || strstr(data,"mall-core") || strstr(data,"order-api")) return 12;
    unsigned int sid=arc4random();
    char answer[8192];
    if(!strcmp(argv[5],"ot-plan") && strstr(data,"before.txt") && strstr(data,"a.txt")) {
        strcpy(answer, PLAN_DATA);
    } else if(!strcmp(argv[5],"ot-code") && strstr(data,"entries") && strstr(data,"operation")) {
        strcpy(answer, CODE_DATA);
    } else if(!strcmp(argv[5],"ot-review") && strstr(data,"diff --git") &&
              strstr(data,"+added") && strstr(data,"-old file") && strstr(data,"+updated")) {
        char *p=strstr(data,"tested_commits_map");
        if(!p || !(p=strstr(p,COMMIT_MARK))) return 13;
        p+=strlen(COMMIT_MARK);
        if(strspn(p,"abcdef0123456789") != 40) return 14;
        strcpy(answer, REVIEW_DATA);
        memcpy(strstr(answer,"XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"),p,40);
    } else return 15;
    char text[10000];
    snprintf(text,sizeof(text),",\"text\":%s", answer);
    event("step_start","step-start","",sid);
    event("text","text",text,sid);
    event("step_finish","step-finish",",\"reason\":\"stop\",\"tokens\":{\"input\":333,"
          "\"output\":123,\"cache\":{\"read\":0,\"write\":0},\"reasoning\":0}",sid);
    return 0;
}
"""
    for key, value in {
        "CONFIG_DATA": literal(config),
        "ROLE_DATA": literal(role),
        "CATALOG_DATA": literal(catalog),
        "PLAN_DATA": literal(json.dumps(plan)),
        "CODE_DATA": literal(json.dumps(dict(files=files))),
        "REVIEW_DATA": literal(json.dumps(review)),
        "COMMIT_MARK": json.dumps(json.dumps(json.dumps(repo) + ': "')[1:-1]),
    }.items():
        source = source.replace(key, value)
    cli = root / "fixture-cli"
    result = subprocess.run(
        ["/usr/bin/clang", "-x", "c", "-", "-o", str(cli)],
        input=source.encode(),
        capture_output=True,
        timeout=40,
        cwd=root,
        env=dict(
            PATH=os.defpath,
            HOME=str(root),
            TMPDIR=str(root / "tmp"),
            CLANG_MODULE_CACHE_PATH=str(root / "tmp/modules"),
        ),
    )
    assert result.returncode == 0
    cli.chmod(0o700)
    return hashlib.sha256(cli.read_bytes()).hexdigest()
