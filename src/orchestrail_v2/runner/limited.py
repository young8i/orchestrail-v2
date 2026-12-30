"""Trusted POSIX child entry point. Apply inherited limits before executing the approved argv.

The parent has already selected the executable and built a private environment.
Running this short entry point with -I -S avoids unsafe preexec_fn use on worker threads.
"""

if __name__ == "__main__":
    import os
    import resource
    import sys

    try:
        limits = [(resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 1024**3)]
        if sys.platform != "darwin":
            limits.append((resource.RLIMIT_DATA, 2 * 1024**3))
        for kind, maximum in limits:
            soft, hard = resource.getrlimit(kind)
            bound = min(i for i in (maximum, soft, hard) if i != resource.RLIM_INFINITY)
            resource.setrlimit(kind, (bound, bound))
        os.execve(sys.argv[1], sys.argv[2:], os.environ)
    except (OSError, ValueError):
        sys.exit(126)
