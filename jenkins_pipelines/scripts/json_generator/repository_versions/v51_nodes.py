import os
from typing import Dict, Set, List, Tuple

IBS_URL_PREFIX = os.environ.get("IBS_URL_PREFIX", "http://download.suse.de/ibs/SUSE:")

v51_uyuni_tools_sles_repos: Dict[str, Set[str]] = {
    "server" : {"/SUSE_Updates_Multi-Linux-Manager-Server-SLE_5.1_x86_64/",
                "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Containers_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Python3_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/"},
    "proxy" : { "/SUSE_Updates_Multi-Linux-Manager-Proxy-SLE_5.1_x86_64/",
                "/SUSE_Updates_Multi-Linux-Manager-Retail-Branch-Server-SLE_5.1_x86_64/",
                "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Containers_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Python3_15-SP7_x86_64/",
                "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/"},
}

v51_uyuni_tools_micro_repos: Dict[str, Dict[str, str]] = {
    "server": {
        "server_uyuni_tools": "/SLFO:/Products:/Multi-Linux-Manager:/5.1:/ToTest/product/repo/Multi-Linux-Manager-Server-5.1-x86_64/"},
    "proxy": {
        "proxy_uyuni_tools": "/SLFO:/Products:/Multi-Linux-Manager:/5.1:/ToTest/product/repo/Multi-Linux-Manager-Proxy-5.1-x86_64/",
        "retail_uyuni_tools": "/SLFO:/Products:/Multi-Linux-Manager:/5.1:/ToTest/product/repo/Multi-Linux-Manager-Retail-Branch-Server-5.1-x86_64/",
        "slmicro6_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-SL-Micro-6-x86_64/"
    }
}

v51_nodes_static_client_tools_repositories: Dict[str, Dict[str, str]] = {
    "slmicro60_minion": {
        "slmicro6_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-SL-Micro-6-x86_64/",
        "slmicro60_salt": "/ALP:/Source:/Standard:/1.0:/Staging:/Z/images/repo/SL-Micro-6.0-x86_64/"
    },
    "slmicro61_minion": {
        "slmicro6_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-SL-Micro-6-x86_64/",
        "slmicro61_salt": "/SLFO:/1.1:/Staging:/Z/images/repo/SL-Micro-6.1-x86_64/"
    },
    "slmicro62_minion": {
        "sles16_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-x86_64/"
    },
    "sles160_minion": {
        "sles16_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-x86_64/"
    },
    "sles161_minion": {
        "sles16_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-x86_64/"
    },
    "slesforsap160_minion": {
        "sles16_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-x86_64/"
    },
    "slesforsap161_minion": {
        "sles16_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-x86_64/"
    },
    "opensuse161arm_minion": {
        "sles16_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-aarch64/"
    },
    "opensuse161ppc_minion": {
        "sles16_client_tools": "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-ppc64le/"
    },
}

v51_nodes_dynamic_client_tools_repos: Dict[str, Set[str]] = {
    "debian13_minion": {"/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/"},
    "raspios13_minion": {"/SUSE_Updates_MultiLinuxManagerTools_Debian-13_aarch64/"},
    "ubuntu2204_minion": {"/SUSE_Updates_MultiLinuxManagerTools_Ubuntu-22.04_x86_64/"},
    "ubuntu2404_minion": {"/SUSE_Updates_MultiLinuxManagerTools_Ubuntu-24.04_x86_64/"},
    "ubuntu2604_minion": {"/SUSE_Updates_MultiLinuxManagerTools_Ubuntu-26.04_x86_64/"},
    "alma8_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-8_x86_64/"},
    "amazon2023_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"},
    "alma9_minion": {"/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"},
    "alma10_minion": {"/SUSE_Updates_MultiLinuxManagerTools_EL-10_x86_64/"},
    "centos7_minion": { "/SUSE_Updates_MultiLinuxManagerTools_RES-7_x86_64/"},
    "liberty9_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"},
    "liberty10_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-10_x86_64/"},
    "openeuler2403_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"},
    "oracle9_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"},
    "oracle10_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-10_x86_64/"},
    "rhel7_minion": { "/SUSE_Updates_MultiLinuxManagerTools_RES-7_x86_64/"},
    "rhel8_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-8_x86_64/"},
    "rhel9_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"},
    "rhel10_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-10_x86_64/"},
    "rocky8_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-8_x86_64/"},
    "rocky9_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"},
    "rocky10_minion": { "/SUSE_Updates_MultiLinuxManagerTools_EL-10_x86_64/"},
    "salt_migration_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/" },
    "sles12sp5_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-12_x86_64/" },
    "sles15sp4_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                         "/SUSE_Updates_SLE-Module-Systems-Management_15-SP4_x86_64/",
                         "/SUSE_Updates_SLE-Product-SLES_15-SP4-LTSS_x86_64/"},
    "sles15sp5_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                         "/SUSE_Updates_SLE-Module-Systems-Management_15-SP5_x86_64/",
                         "/SUSE_Updates_SLE-Product-SLES_15-SP5-LTSS_x86_64/"},
    "sles15sp5s390_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_s390x/",
                             "/SUSE_Updates_SLE-Module-Systems-Management_15-SP5_s390x/",
                             "/SUSE_Updates_SLE-Product-SLES_15-SP5-LTSS_s390x/"},
    "sles15sp6_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                         "/SUSE_Updates_SLE-Module-Development-Tools_15-SP6_x86_64/",
                         "/SUSE_Updates_SLE-Module-Systems-Management_15-SP6_x86_64/",
                         "/SUSE_Updates_SLE-Product-SLES_15-SP6-LTSS_x86_64/"},
    "sles15sp7_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                         "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
                         "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/",
                         "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
                         "/SUSE_Updates_SLE-Module-Python3_15-SP7_x86_64/",
                         "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/",
                         "/SUSE_Updates_SLE-Module-Development-Tools_15-SP7_x86_64/",
                         "/SUSE_Updates_SLE-Module-Systems-Management_15-SP7_x86_64/",
                         "/SUSE_Updates_SLE-Product-SLES_15-SP7-LTSS_x86_64/"},
    "slesforsap15sp5_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                                "/SUSE_Updates_SLE-Module-Systems-Management_15-SP5_x86_64/",
                                "/SUSE_Updates_SLE-Product-SLES_SAP_15-SP5_x86_64/",
                                "/SUSE_Updates_SLE-Module-SAP-Applications_15-SP5_x86_64/",
                                "/SUSE_Updates_SLE-Product-HA_15-SP5_x86_64/"},
    "slesforsap15sp6_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                                "/SUSE_Updates_SLE-Module-Development-Tools_15-SP6_x86_64/",
                                "/SUSE_Updates_SLE-Module-Systems-Management_15-SP6_x86_64/",
                                "/SUSE_Updates_SLE-Product-SLES_SAP_15-SP6_x86_64/",
                                "/SUSE_Updates_SLE-Module-SAP-Applications_15-SP6_x86_64/",
                                "/SUSE_Updates_SLE-Product-HA_15-SP6_x86_64/"},
    "slesforsap15sp7_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
                                "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
                                "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/",
                                "/SUSE_Updates_SLE-Module-Python3_15-SP7_x86_64/",
                                "/SUSE_Updates_SLE-Module-Development-Tools_15-SP7_x86_64/",
                                "/SUSE_Updates_SLE-Module-Systems-Management_15-SP7_x86_64/",
                                "/SUSE_Updates_SLE-Product-SLES_SAP_15-SP7_x86_64/",
                                "/SUSE_Updates_SLE-Module-SAP-Applications_15-SP7_x86_64/",
                                "/SUSE_Updates_SLE-Product-HA_15-SP7_x86_64/"},
    "slemicro53_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-Micro-5_x86_64/",
                          "/SUSE_Updates_SLE-Micro_5.3_x86_64/"},
    "slemicro54_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-Micro-5_x86_64/",
                          "/SUSE_Updates_SLE-Micro_5.4_x86_64/"},
    "slemicro55_minion": { "/SUSE_Updates_MultiLinuxManagerTools_SLE-Micro-5_x86_64/",
                          "/SUSE_Updates_SLE-Micro_5.5_x86_64/"}
}

def get_v51_static_and_client_tools(
    variant: str = "micro",
) -> Tuple[Dict[str, Dict[str, str]], Dict[str, List[str]]]:
    """
    Generate the full set of static and dynamic client tool repositories for MLM 5.1.

    The function merges static client repositories with Uyuni server/proxy repositories
    and returns a pair (static_repos, dynamic_repos) in a deterministic form.

    Parameters:
        variant (str): Either "micro" or "sles", determines which Uyuni tool set to use.
                       "micro" -> v51_uyuni_tools_micro_repos (goes into static_repos)
                       "sles"  -> v51_uyuni_tools_sles_repos  (goes into dynamic_repos)

    Returns:
        Tuple[
            Dict[str, Dict[str, str]],  # static_repos
                - Maps node IDs (e.g. "slmicro60_minion", and "server"/"proxy" for the
                  'micro' variant) to {repo_name: full_IBS_URL}. Full URLs are built by
                  prepending IBS_URL_PREFIX to the configured path fragments.
            Dict[str, List[str]]        # dynamic_repos
                - Maps dynamic nodes (e.g. "ubuntu2604_minion", and "server"/"proxy" for
                  the 'sles' variant) to a sorted list of maintenance-path suffixes
                  (e.g. "/SUSE_Updates_MultiLinuxManagerTools_Ubuntu-26.04_x86_64/").
                  These are NOT full URLs: callers combine them with
                  IBS_MAINTENANCE_URL_PREFIX and an MI id via
                  create_url(mi_id, suffix) in maintenance_json_generator.py.
        ]

    Type and structure notes:
    1. Static repositories:
       - Input: v51_nodes_static_client_tools_repositories (Dict[str, Dict[str, str]])
       - Merged with Uyuni server/proxy repos for the 'micro' variant.
       - Output: Dict[str, Dict[str, str]] with full IBS URLs.

    2. Dynamic client tool repositories:
       - Input: v51_nodes_dynamic_client_tools_repos (Dict[str, Set[str]])
       - Merged with Uyuni server/proxy repos for the 'sles' variant.
       - Output: Dict[str, List[str]] with sorted maintenance-path suffixes.
       - Mirrors the pattern in v52: sets of paths are converted to sorted lists.

    Example:
        static_repos, dynamic_repos = get_v51_static_and_client_tools("micro")
        static_repos["server"]["server_uyuni_tools"]   # full URL
        dynamic_repos["ubuntu2604_minion"][0]          # maintenance suffix
        # Example for the sles variant:
        # static_repos, dynamic_repos = get_v51_static_and_client_tools("sles")
        # dynamic_repos["server"][0]                   # maintenance suffix
    """
    # 1. Initialize static repositories with IBS prefix
    static_repos: Dict[str, Dict[str, str]] = {
        key: {name: f"{IBS_URL_PREFIX}{path}" for name, path in subdict.items()}
        for key, subdict in v51_nodes_static_client_tools_repositories.items()
    }

    # 2. Initialize dynamic repositories with a *copy* to be able to modify the sets
    # Note: The final conversion to List[str] with sorting is done later.
    dynamic_maintenance_repos: Dict[str, Set[str]] = {
        key: set(paths) for key, paths in v51_nodes_dynamic_client_tools_repos.items()
    }

    # 3. Select Uyuni tools based on variant and merge into the appropriate structure
    if variant == "micro":
        uyuni_tools = v51_uyuni_tools_micro_repos
        # Merge uyuni server/proxy into static_repos for 'micro' variant
        for key in ("server", "proxy"):
            if key not in static_repos:
                static_repos[key] = {}
            # uyuni_tools is Dict[str, Dict[str, str]]
            for name, path in uyuni_tools.get(key, {}).items():
                static_repos[key][name] = f"{IBS_URL_PREFIX}{path}"

    elif variant == "sles":
        uyuni_tools = v51_uyuni_tools_sles_repos
        # Merge uyuni server/proxy into dynamic_maintenance_repos for 'sles' variant
        for key in ("server", "proxy"):
            if key not in dynamic_maintenance_repos:
                dynamic_maintenance_repos[key] = set()
            # uyuni_tools is Dict[str, Set[str]]
            # name is the path, which is added to the set of paths for the node
            for path in uyuni_tools.get(key, set()):
                dynamic_maintenance_repos[key].add(path)

    else:
        raise ValueError(f"Invalid variant '{variant}'. Choose from: 'micro', 'sles'")

    dynamic_repos_sorted: Dict[str, List[str]] = {
        key: sorted(paths) for key, paths in dynamic_maintenance_repos.items()
    }
    return static_repos, dynamic_repos_sorted
