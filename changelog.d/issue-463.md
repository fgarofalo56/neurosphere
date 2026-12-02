### Fixed
- **infra:** the hosted `everything-on` profile no longer sets `NS_MCP_AUDIENCES`. Its JSON-list
  value started with `[`, which ARM re-reads as a template expression inside the nested App Service
  module, so the deployment failed with `InvalidTemplate`. The MCP server already defaults its
  audience to `NS_MCP_RESOURCE_SERVER_URL`, so the accepted audience is unchanged. A new offline test
  fails when any rendered app setting is a JSON array literal.
