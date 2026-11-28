# DSpace OAI crosswalks

The bundled stylesheets originate in DSpace 9.1, commit
`1af2454045e41d0e8c414c4e9b9e61cba73593fe`, under the bundled BSD 3-Clause
[LICENSE](LICENSE) and [NOTICE](NOTICE). The OAI provider defines the
`openaire4` preparatory transformer and literature context in its
[configuration](https://github.com/DSpace/DSpace/blob/1af2454045e41d0e8c414c4e9b9e61cba73593fe/dspace/config/crosswalks/oai/xoai.xml).
Upstream paths below are relative to
[dspace/config/crosswalks/oai/](https://github.com/DSpace/DSpace/tree/1af2454045e41d0e8c414c4e9b9e61cba73593fe/dspace/config/crosswalks/oai).

| Upstream path | Upstream SHA-256 | Local adaptation |
|---|---|---|
| `metadataFormats/dim.xsl` | `a39d1ac2595cb8aea896ce9c8544175262c5a95563d66e3f2596c1470e4bdd86` | Upstream bytes |
| `metadataFormats/mods.xsl` | `426b11fba4c08fd7c11da7cc2faf39550a18866de88fd39b16d203e3802b56ab` | Schema location points to the MODS 3.8 profile validated by dARK |
| `metadataFormats/oai_dc.xsl` | `46fd9a058d4788fffa3fbcd9c69683df7c588ed691ef042be3a8d6073fa97388` | Carry XOAI language qualifiers into `xml:lang` |
| `metadataFormats/oai_openaire.xsl` | `e6059257792538a12022af7f254c037eff58ba3054faf66aadae93b55764c195` | XPath 1.0 suffix and URL checks, EXSLT conversion of related-entity result trees, resource DOI emitted as an alternate identifier |
| `transformers/openaire4.xsl` | `a6c6a5e7c99d9293707e8fcadb8ec4f69171161a540b8bc8179c9d48bb868740` | Upstream bytes |

The packaged files run with XSLT file and network access disabled. Run
`shasum -a 256 app/crosswalks/dspace/*.xsl` to inspect the installed copies.
