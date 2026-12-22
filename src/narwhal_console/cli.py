"""Command line entry point."""
import argparse

from .server import serve


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="narwhal-console",
        description="Narwhal Console: simulated underwater LiDAR scanner control",
    )
    sub = parser.add_subparsers(dest="action")
    srv = sub.add_parser("serve", help="run the control server and simulator")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8770)
    srv.add_argument("--udp-target", default=None,
                     help="HOST:PORT to stream simulated NWP1 datagrams (e.g. a narwhal-topo receiver)")
    args = parser.parse_args(argv)
    if args.action != "serve":
        parser.print_help()
        return 2
    udp_target = None
    if args.udp_target:
        host, _, port = args.udp_target.rpartition(":")
        if not host or not port.isdigit():
            parser.error("--udp-target must be HOST:PORT")
        udp_target = (host, int(port))
    serve(args.host, args.port, udp_target)
    return 0
