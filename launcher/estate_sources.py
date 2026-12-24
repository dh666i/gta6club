"""Verified archive identities. Only MIRRORS are hosted on CNB."""
MIRRORS = frozenset(('leonida-registry', 'phone-kit', 'real-garages', 'that-rv-life'))
SOURCES = {
    "real-garages": {
        "version": "0.20.0-beta.2",
        "asset": "real-garages-vi-0.20.0-beta.2.zip",
        "bytes": 1503536,
        "sha256": "193cdc334fa64fb3d12fd25151817a32a2dfedf9a00e28eae474a95216dee7a5",
        "url": "https://github.com/korpsicle/real-garages-vi/releases/download/v0.20.0-beta.2/real-garages-vi-0.20.0-beta.2.zip"
    },
    "leonida-registry": {
        "version": "0.4.0",
        "asset": "leonida-registry-0.4.0-club-r1.zip",
        "bytes": 1579655,
        "sha256": "525c406c8d0b852ee8e220851eec4ef1098d4a081cbcfde9c902d40f66a16d74",
        "url": "https://github.com/bradl3y21/leonida-registry/releases/download/v0.4.0/leonida-registry-0.4.0.zip"
    },
    "phone-kit": {
        "version": "0.3.0",
        "asset": "dazacode.phone-kit-0.3.0.zip",
        "bytes": 289747,
        "sha256": "85332443295f42342b239212cfea98dff1822609f5476ad7ac627c6690140539",
        "url": "https://github.com/dazacode/phone-kit/releases/download/v0.3.0/dazacode.phone-kit-0.3.0.zip"
    },
    "homestead": {
        "version": "0.3.1",
        "asset": "Homestead-0.3.1.zip",
        "bytes": 92370798,
        "sha256": "ba7f86cdfca5385c19dc78e04f6e791259752b46dbecc1063981bf7abc3e2734",
        "url": "https://git.gtahub.st/seven/homestead/releases/download/v0.3.1/Homestead-0.3.1.zip"
    },
    "rent-mod": {
        "version": "1.0.0",
        "asset": "gta6-rent-mod-v1.0.zip",
        "bytes": 189397,
        "sha256": "1646599a5fae9300ea7ceab8a930bfb935dbdbb382e1086e68087751fe81e76a",
        "url": "https://github.com/extralifemike/gta6-rent-mod/releases/download/v1.0/gta6-rent-mod-v1.0.zip"
    },
    "that-rv-life": {
        "version": "0.9.0",
        "asset": "That-RV-Life-v0.9.0.zip",
        "bytes": 2425749,
        "sha256": "e6b9ddae8bc7ab6551d697cd3735fd49d8f2af8d0d8c2808cf452d406f76fce7",
        "url": "https://github.com/ItsOutlawzs/That-RV-Life/releases/download/v0.9.0/That-RV-Life-v0.9.0.zip"
    }
}
