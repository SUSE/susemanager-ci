"""Tests for the version specific node builders in repository_versions/."""

import copy
import unittest
from unittest.mock import patch

from repository_versions import (
    nodes_by_version,
    static_51_micro, dynamic_51_micro, static_51_sles, dynamic_51_sles,
    static_52_micro, dynamic_52_micro, static_52_sles, dynamic_52_sles,
    static_53_micro_beta, dynamic_53_micro_beta, static_53_sles_beta, dynamic_53_sles_beta,
)
from repository_versions import v51_nodes, v52_nodes, v53_nodes
from repository_versions.v51_nodes import get_v51_static_and_client_tools
from repository_versions.v52_nodes import get_v52_static_and_client_tools
from repository_versions.v53_nodes import get_v53_static_and_client_tools

PREFIX = "http://download.suse.de/ibs/SUSE:"

SLES15_MODULES_SP7 = [
    "/SUSE_Updates_SLE-Module-Basesystem_15-SP7_x86_64/",
    "/SUSE_Updates_SLE-Module-Containers_15-SP7_x86_64/",
    "/SUSE_Updates_SLE-Module-Python3_15-SP7_x86_64/",
    "/SUSE_Updates_SLE-Module-Server-Applications_15-SP7_x86_64/",
]

SLE16_NODES = (
    "slmicro62_minion", "sles160_minion", "sles161_minion", "slesforsap160_minion",
    "slesforsap161_minion", "opensuse161arm_minion", "opensuse161ppc_minion",
)


def _builders():
    """(label, builder, kwargs) for every stable builder."""
    return [
        ("v51", get_v51_static_and_client_tools, {}),
        ("v52", get_v52_static_and_client_tools, {}),
        ("v53-beta", get_v53_static_and_client_tools, {"beta": True}),
    ]


class CommonBuilderBehaviourTest(unittest.TestCase):

    def test_every_builder_defaults_to_the_micro_variant(self):
        self.assertEqual(get_v51_static_and_client_tools(), get_v51_static_and_client_tools("micro"))
        self.assertEqual(get_v52_static_and_client_tools(), get_v52_static_and_client_tools("micro"))
        self.assertEqual(
            get_v53_static_and_client_tools(beta=True),
            get_v53_static_and_client_tools("micro", beta=True),
        )
        self.assertNotEqual(get_v51_static_and_client_tools(), get_v51_static_and_client_tools("sles"))

    def test_an_unknown_variant_is_rejected_with_the_choices(self):
        for label, builder, kwargs in _builders():
            for variant in ("", "SLES", "micro ", "sle"):
                with self.subTest(builder=label, variant=variant):
                    with self.assertRaises(ValueError) as ctx:
                        builder(variant, **kwargs)
                    self.assertEqual(
                        str(ctx.exception),
                        f"Invalid variant '{variant}'. Choose from: 'micro', 'sles'",
                    )

    def test_static_repos_hold_full_ibs_urls(self):
        for label, builder, kwargs in _builders():
            for variant in ("micro", "sles"):
                static, _dynamic = builder(variant, **kwargs)
                for node, repos in static.items():
                    for name, url in repos.items():
                        with self.subTest(builder=label, variant=variant, node=node, repo=name):
                            self.assertTrue(url.startswith(PREFIX + "/"), url)
                            self.assertTrue(url.endswith("/"), url)
                            self.assertNotIn(PREFIX + PREFIX, url)

    def test_dynamic_repos_are_sorted_duplicate_free_path_suffixes(self):
        for label, builder, kwargs in _builders():
            for variant in ("micro", "sles"):
                _static, dynamic = builder(variant, **kwargs)
                self.assertTrue(dynamic)
                for node, paths in dynamic.items():
                    with self.subTest(builder=label, variant=variant, node=node):
                        self.assertIsInstance(paths, list)
                        self.assertTrue(paths)
                        self.assertEqual(paths, sorted(set(paths)))
                        for path in paths:
                            self.assertTrue(path.startswith("/SUSE_Updates_"), path)
                            self.assertTrue(path.endswith("/"), path)

    def test_the_micro_variant_has_server_and_proxy_only_in_static(self):
        for label, builder, kwargs in _builders():
            static, dynamic = builder("micro", **kwargs)
            with self.subTest(builder=label):
                self.assertIn("server", static)
                self.assertIn("proxy", static)
                self.assertNotIn("server", dynamic)
                self.assertNotIn("proxy", dynamic)

    def test_the_sles_variant_has_server_and_proxy_in_dynamic(self):
        for label, builder, kwargs in _builders():
            _static, dynamic = builder("sles", **kwargs)
            with self.subTest(builder=label):
                self.assertIn("server", dynamic)
                self.assertIn("proxy", dynamic)

    def test_the_two_variants_share_the_same_client_minions(self):
        for label, builder, kwargs in _builders():
            micro_static, micro_dynamic = builder("micro", **kwargs)
            sles_static, sles_dynamic = builder("sles", **kwargs)
            with self.subTest(builder=label):
                minions = lambda d: {n for n in d if n.endswith("_minion")}
                self.assertEqual(minions(micro_static), minions(sles_static))
                self.assertEqual(minions(micro_dynamic), minions(sles_dynamic))
                for node in minions(micro_dynamic):
                    self.assertEqual(micro_dynamic[node], sles_dynamic[node])

    def test_builders_do_not_alter_the_shared_source_tables(self):
        modules = (v51_nodes, v52_nodes, v53_nodes)
        tables = [
            (m, name) for m in modules for name in dir(m)
            if isinstance(getattr(m, name), dict) and name.startswith("v5")
        ]
        before = {(m.__name__, n): copy.deepcopy(getattr(m, n)) for m, n in tables}
        for _label, builder, kwargs in _builders():
            for variant in ("micro", "sles"):
                static, dynamic = builder(variant, **kwargs)
                # mutate what was handed out, the sources must not change
                for repos in static.values():
                    repos["injected"] = "x"
                static["injected_node"] = {}
                for paths in dynamic.values():
                    paths.append("/injected/")
                dynamic["injected_node"] = []
        after = {(m.__name__, n): getattr(m, n) for m, n in tables}
        self.assertEqual(before, after)

    def test_two_calls_give_independent_results(self):
        for _label, builder, kwargs in _builders():
            first_static, first_dynamic = builder("sles", **kwargs)
            first_static["server"] = {"gone": "x"}
            first_dynamic["server"].append("/x/")
            second_static, second_dynamic = builder("sles", **kwargs)
            self.assertNotEqual(second_static.get("server"), {"gone": "x"})
            self.assertNotIn("/x/", second_dynamic["server"])


class V51NodesTest(unittest.TestCase):

    def test_micro_static_server_and_proxy_urls(self):
        static, _dynamic = get_v51_static_and_client_tools("micro")
        self.assertEqual(static["server"], {
            "server_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.1:/ToTest/product/repo/Multi-Linux-Manager-Server-5.1-x86_64/",
        })
        self.assertEqual(static["proxy"], {
            "proxy_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.1:/ToTest/product/repo/Multi-Linux-Manager-Proxy-5.1-x86_64/",
            "retail_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.1:/ToTest/product/repo/Multi-Linux-Manager-Retail-Branch-Server-5.1-x86_64/",
            "slmicro6_client_tools": PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-SL-Micro-6-x86_64/",
        })

    def test_sles_has_no_static_server_or_proxy(self):
        static, _dynamic = get_v51_static_and_client_tools("sles")
        self.assertNotIn("server", static)
        self.assertNotIn("proxy", static)

    def test_sles_dynamic_server_and_proxy_paths(self):
        _static, dynamic = get_v51_static_and_client_tools("sles")
        self.assertEqual(dynamic["server"], [
            "/SUSE_Updates_Multi-Linux-Manager-Server-SLE_5.1_x86_64/",
            *SLES15_MODULES_SP7,
        ])
        self.assertEqual(dynamic["proxy"], [
            "/SUSE_Updates_Multi-Linux-Manager-Proxy-SLE_5.1_x86_64/",
            "/SUSE_Updates_Multi-Linux-Manager-Retail-Branch-Server-SLE_5.1_x86_64/",
            "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
            *SLES15_MODULES_SP7,
        ])

    def test_static_client_tools_nodes(self):
        static, _dynamic = get_v51_static_and_client_tools("sles")
        self.assertEqual(sorted(static), sorted(("slmicro60_minion", "slmicro61_minion", *SLE16_NODES)))
        self.assertEqual(static["slmicro60_minion"], {
            "slmicro6_client_tools": PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-SL-Micro-6-x86_64/",
            "slmicro60_salt": PREFIX + "/ALP:/Source:/Standard:/1.0:/Staging:/Z/images/repo/SL-Micro-6.0-x86_64/",
        })
        self.assertEqual(static["slmicro61_minion"], {
            "slmicro6_client_tools": PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-SL-Micro-6-x86_64/",
            "slmicro61_salt": PREFIX + "/SLFO:/1.1:/Staging:/Z/images/repo/SL-Micro-6.1-x86_64/",
        })
        sle16 = PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-SLE-16-"
        for node, arch in (
            ("slmicro62_minion", "x86_64"), ("sles160_minion", "x86_64"), ("sles161_minion", "x86_64"),
            ("slesforsap160_minion", "x86_64"), ("slesforsap161_minion", "x86_64"),
            ("opensuse161arm_minion", "aarch64"), ("opensuse161ppc_minion", "ppc64le"),
        ):
            self.assertEqual(static[node], {"sles16_client_tools": f"{sle16}{arch}/"}, node)

    def test_dynamic_client_minions_exact_paths(self):
        _static, dynamic = get_v51_static_and_client_tools("micro")
        mlm = "/SUSE_Updates_MultiLinuxManagerTools_"
        self.assertEqual(dynamic["debian13_minion"], [mlm + "Debian-13_x86_64/"])
        self.assertEqual(dynamic["raspios13_minion"], [mlm + "Debian-13_aarch64/"])
        self.assertEqual(dynamic["ubuntu2604_minion"], [mlm + "Ubuntu-26.04_x86_64/"])
        self.assertEqual(dynamic["centos7_minion"], [mlm + "RES-7_x86_64/"])
        self.assertEqual(dynamic["amazon2023_minion"], [mlm + "EL-9_x86_64/"])
        self.assertEqual(dynamic["sles12sp5_minion"], [mlm + "SLE-12_x86_64/"])
        self.assertEqual(dynamic["sles15sp5s390_minion"], [
            mlm + "SLE-15_s390x/",
            "/SUSE_Updates_SLE-Module-Systems-Management_15-SP5_s390x/",
            "/SUSE_Updates_SLE-Product-SLES_15-SP5-LTSS_s390x/",
        ])
        self.assertEqual(dynamic["slemicro55_minion"], [
            mlm + "SLE-Micro-5_x86_64/", "/SUSE_Updates_SLE-Micro_5.5_x86_64/",
        ])
        self.assertEqual(len(dynamic["sles15sp7_minion"]), 7)  # two repos are listed twice in the source
        self.assertEqual(len(dynamic["slesforsap15sp7_minion"]), 9)

    def test_module_level_pairs_match_the_builder(self):
        self.assertEqual((static_51_micro, dynamic_51_micro), get_v51_static_and_client_tools("micro"))
        self.assertEqual((static_51_sles, dynamic_51_sles), get_v51_static_and_client_tools("sles"))


class V52NodesTest(unittest.TestCase):

    def test_uses_the_v51_client_tools(self):
        for variant in ("micro", "sles"):
            static52, dynamic52 = get_v52_static_and_client_tools(variant)
            static51, dynamic51 = get_v51_static_and_client_tools(variant)
            for node, repos in static51.items():
                if node in ("server", "proxy"):
                    continue
                self.assertEqual(static52[node], repos, node)
            for node, paths in dynamic51.items():
                if node in ("server", "proxy"):
                    continue
                self.assertEqual(dynamic52[node], paths, node)

    def test_micro_static_server_and_proxy_urls(self):
        static, dynamic = get_v52_static_and_client_tools("micro")
        self.assertEqual(static["server"], {
            "server_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.2:/ToTest/product/repo/Multi-Linux-Manager-Server-5.2-x86_64/",
        })
        self.assertEqual(static["proxy"], {
            "proxy_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.2:/ToTest/product/repo/Multi-Linux-Manager-Proxy-5.2-x86_64/",
            "retail_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.2:/ToTest/product/repo/Multi-Linux-Manager-Retail-Branch-Server-5.2-x86_64/",
            "slmicro6_client_tools": PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-SL-Micro-6-x86_64/",
        })
        self.assertNotIn("server", dynamic)

    def test_sles_static_totest_image_repos(self):
        static, _dynamic = get_v52_static_and_client_tools("sles")
        self.assertEqual(static["server"], {
            "mlm52_sles_totest_images_sp7": PREFIX + "/SLE-15-SP7:/Update:/Products:/MultiLinuxManager52:/ToTest/images-SP7/repo/SUSE-Multi-Linux-Manager-Server-SLE-5.2-POOL-x86_64-Media1/",
        })
        self.assertEqual(static["proxy"], {
            "mlm52_sles_totest_images_sp7_proxy": PREFIX + "/SLE-15-SP7:/Update:/Products:/MultiLinuxManager52:/ToTest/images-SP7/repo/SUSE-Multi-Linux-Manager-Proxy-SLE-5.2-POOL-x86_64-Media1/",
        })

    def test_sles_dynamic_server_and_proxy_paths(self):
        _static, dynamic = get_v52_static_and_client_tools("sles")
        self.assertEqual(dynamic["server"], [
            "/SUSE_Updates_Multi-Linux-Manager-Server-SLE_5.2_x86_64/",
            *SLES15_MODULES_SP7,
        ])
        self.assertEqual(dynamic["proxy"], [
            "/SUSE_Updates_Multi-Linux-Manager-Proxy-SLE_5.2_x86_64/",
            "/SUSE_Updates_Multi-Linux-Manager-Retail-Branch-Server-SLE_5.2_x86_64/",
            "/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/",
            *SLES15_MODULES_SP7,
        ])

    def test_module_level_pairs_match_the_builder(self):
        self.assertEqual((static_52_micro, dynamic_52_micro), get_v52_static_and_client_tools("micro"))
        self.assertEqual((static_52_sles, dynamic_52_sles), get_v52_static_and_client_tools("sles"))


class V53NodesTest(unittest.TestCase):

    def test_non_beta_is_not_implemented(self):
        for args in ((), ("micro",), ("sles",), ("bogus",)):
            with self.assertRaises(NotImplementedError) as ctx:
                get_v53_static_and_client_tools(*args)
            self.assertEqual(str(ctx.exception), "5.3 non-beta is not yet implemented")
        with self.assertRaises(NotImplementedError):
            get_v53_static_and_client_tools("micro", beta=False)

    def test_micro_beta_static_server_and_proxy_urls(self):
        static, dynamic = get_v53_static_and_client_tools("micro", beta=True)
        self.assertEqual(static["server"], {
            "server_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.3:/ToTest/product/repo/Multi-Linux-Manager-Server-5.3-x86_64/",
        })
        self.assertEqual(static["proxy"], {
            "proxy_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.3:/ToTest/product/repo/Multi-Linux-Manager-Proxy-5.3-x86_64/",
            "retail_uyuni_tools": PREFIX + "/SLFO:/Products:/Multi-Linux-Manager:/5.3:/ToTest/product/repo/Multi-Linux-Manager-Retail-Branch-Server-5.3-x86_64/",
            "slmicro6_client_tools": PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools-Beta:/SL-Micro-6:/ToTest/product/repo/Multi-Linux-ManagerTools-Beta-SL-Micro-6-x86_64/",
        })
        self.assertNotIn("server", dynamic)

    def test_sles_beta_static_totest_image_repos(self):
        static, _dynamic = get_v53_static_and_client_tools("sles", beta=True)
        self.assertEqual(static["server"], {
            "mlm53_sles_beta_totest_images_sp7": PREFIX + "/SLE-15-SP7:/Update:/Products:/MultiLinuxManager53:/ToTest/images-SP7/repo/SUSE-Multi-Linux-Manager-Server-SLE-5.3-POOL-x86_64-Media1/",
        })
        self.assertEqual(static["proxy"], {
            "mlm53_sles_beta_totest_images_sp7_proxy": PREFIX + "/SLE-15-SP7:/Update:/Products:/MultiLinuxManager53:/ToTest/images-SP7/repo/SUSE-Multi-Linux-Manager-Proxy-SLE-5.3-POOL-x86_64-Media1/",
        })

    def test_sles_beta_dynamic_server_and_proxy_paths(self):
        _static, dynamic = get_v53_static_and_client_tools("sles", beta=True)
        self.assertEqual(dynamic["server"], [
            "/SUSE_Updates_Multi-Linux-Manager-Server-SLE_5.3_x86_64/",
            *SLES15_MODULES_SP7,
        ])
        self.assertEqual(dynamic["proxy"], [
            "/SUSE_Updates_Multi-Linux-Manager-Proxy-SLE_5.3_x86_64/",
            "/SUSE_Updates_Multi-Linux-Manager-Retail-Branch-Server-SLE_5.3_x86_64/",
            "/SUSE_Updates_MultiLinuxManagerTools-Beta_SLE-15_x86_64/",
            *SLES15_MODULES_SP7,
        ])

    def test_beta_client_minions_use_beta_tools_only(self):
        static, dynamic = get_v53_static_and_client_tools("micro", beta=True)
        self.assertEqual(sorted(n for n in static if n.endswith("_minion")), sorted(SLE16_NODES))
        for node in SLE16_NODES:
            self.assertIn("MultiLinuxManagerTools-Beta:/SLES-16:/ToTest", static[node]["sles16_client_tools"])
        for node, paths in dynamic.items():
            if node.endswith("_minion"):
                self.assertTrue(any("MultiLinuxManagerTools-Beta_" in p for p in paths), node)
        self.assertEqual(
            static["opensuse161arm_minion"]["sles16_client_tools"],
            PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools-Beta:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-Beta-SLE-16-aarch64/",
        )
        self.assertEqual(
            static["opensuse161ppc_minion"]["sles16_client_tools"],
            PREFIX + "/SLFO:/Products:/MultiLinuxManagerTools-Beta:/SLES-16:/ToTest/product/repo/Multi-Linux-ManagerTools-Beta-SLE-16-ppc64le/",
        )

    def test_beta_dynamic_minions_exact_paths(self):
        _static, dynamic = get_v53_static_and_client_tools("sles", beta=True)
        beta = "/SUSE_Updates_MultiLinuxManagerTools-Beta_"
        self.assertEqual(dynamic["debian13_minion"], [beta + "Debian-13_x86_64/"])
        self.assertEqual(dynamic["ubuntu2604_minion"], [beta + "Ubuntu-26.04_x86_64/"])
        self.assertEqual(dynamic["rocky10_minion"], [beta + "EL-10_x86_64/"])
        self.assertEqual(dynamic["sles12sp5_minion"], [beta + "SLE-12_x86_64/"])
        self.assertEqual(dynamic["slemicro54_minion"], [
            beta + "SLE-Micro-5_x86_64/", "/SUSE_Updates_SLE-Micro_5.4_x86_64/",
        ])
        self.assertEqual(len(dynamic["slesforsap15sp7_minion"]), 9)
        self.assertEqual(len(dynamic["sles15sp7_minion"]), 7)

    def test_module_level_pairs_match_the_builder(self):
        self.assertEqual(
            (static_53_micro_beta, dynamic_53_micro_beta), get_v53_static_and_client_tools("micro", beta=True))
        self.assertEqual(
            (static_53_sles_beta, dynamic_53_sles_beta), get_v53_static_and_client_tools("sles", beta=True))


class NodesByVersionTest(unittest.TestCase):

    def test_the_supported_versions(self):
        self.assertEqual(
            sorted(nodes_by_version),
            ["51-micro", "51-sles", "52-micro", "52-sles", "53-micro-beta", "53-sles-beta"],
        )

    def test_every_version_maps_to_its_own_static_and_dynamic_tables(self):
        expected = {
            "51-sles": (static_51_sles, dynamic_51_sles),
            "51-micro": (static_51_micro, dynamic_51_micro),
            "52-sles": (static_52_sles, dynamic_52_sles),
            "52-micro": (static_52_micro, dynamic_52_micro),
            "53-sles-beta": (static_53_sles_beta, dynamic_53_sles_beta),
            "53-micro-beta": (static_53_micro_beta, dynamic_53_micro_beta),
        }
        for version, (static, dynamic) in expected.items():
            with self.subTest(version=version):
                self.assertEqual(sorted(nodes_by_version[version]), ["dynamic", "static"])
                self.assertIs(nodes_by_version[version]["static"], static)
                self.assertIs(nodes_by_version[version]["dynamic"], dynamic)

    def test_the_variant_in_the_name_selects_the_variant_of_the_tables(self):
        for version, nodes in nodes_by_version.items():
            with self.subTest(version=version):
                if "micro" in version:
                    self.assertIn("server", nodes["static"])
                    self.assertNotIn("server", nodes["dynamic"])
                else:
                    self.assertIn("server", nodes["dynamic"])
                    self.assertNotIn("server_uyuni_tools", nodes["static"].get("server", {}))

    def test_the_product_version_in_the_name_selects_the_product_repos(self):
        for version, nodes in nodes_by_version.items():
            product = f"{version[0]}.{version[1]}"
            text = repr(nodes)
            with self.subTest(version=version):
                self.assertIn(f"SLE_{product}_x86_64" if "sles" in version else f"Manager-Server-{product}-x86_64", text)


if __name__ == "__main__":
    unittest.main()


class KeysThatAlreadyExistTest(unittest.TestCase):
    """server and proxy are normally not in the source tables of the client tools: when they are, the builders add to
    them and do not replace them"""

    @staticmethod
    def with_server_and_proxy(module, static_name, dynamic_name):
        static = {key: {'existing_%s' % key: '/Existing/%s/' % key} for key in ('server', 'proxy')}
        dynamic = {key: {'/existing/%s' % key} for key in ('server', 'proxy')}
        return (patch.dict(getattr(module, static_name), static),
                patch.dict(getattr(module, dynamic_name), dynamic))

    def check(self, builder, module, static_name, dynamic_name, **kwargs):
        static_patch, dynamic_patch = self.with_server_and_proxy(module, static_name, dynamic_name)
        with static_patch, dynamic_patch:
            micro_static, micro_dynamic = builder('micro', **kwargs)
            sles_static, sles_dynamic = builder('sles', **kwargs)
        for key in ('server', 'proxy'):
            # micro: the tools of Uyuni are added to the static repos that were there
            self.assertEqual(micro_static[key]['existing_%s' % key], v51_nodes.IBS_URL_PREFIX + '/Existing/%s/' % key)
            self.assertGreater(len(micro_static[key]), 1)
            self.assertEqual(micro_dynamic[key], ['/existing/%s' % key])
            # sles: the maintenance paths are added to the dynamic repos that were there
            self.assertIn('/existing/%s' % key, sles_dynamic[key])
            self.assertGreater(len(sles_dynamic[key]), 1)
            self.assertEqual(sles_dynamic[key], sorted(sles_dynamic[key]))
            self.assertEqual(sles_static[key].get('existing_%s' % key), v51_nodes.IBS_URL_PREFIX + '/Existing/%s/' % key)

    def test_v51(self):
        self.check(get_v51_static_and_client_tools, v51_nodes, 'v51_nodes_static_client_tools_repositories',
                   'v51_nodes_dynamic_client_tools_repos')

    def test_v52(self):
        self.check(get_v52_static_and_client_tools, v51_nodes, 'v51_nodes_static_client_tools_repositories',
                   'v51_nodes_dynamic_client_tools_repos')

    def test_v53_beta(self):
        self.check(get_v53_static_and_client_tools, v53_nodes, 'v53_nodes_static_client_tools_repositories_beta',
                   'v53_nodes_dynamic_client_tools_repos_beta', beta=True)
