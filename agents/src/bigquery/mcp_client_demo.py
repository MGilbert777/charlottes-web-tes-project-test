import asyncio
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession

async def run_mcp_demo():
    print("Connecting to BigQuery MCP server...")
    
    # We assume the official server can be run via npx.
    # If it's not published, you might need to specify the path to the built JS file.
    # Example: command="node", args=["/path/to/modelcontextprotocol-servers/src/bigquery/dist/index.js"]
    
    # Let's try the likely npx package name.
    server_params = StdioServerParameters(
        command="npx",
        args=["-y", "@modelcontextprotocol/server-bigquery"]
    )
    
    try:
        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                # Initialize the session
                await session.initialize()
                print("Session initialized successfully.")
                
                # List available tools
                tools_result = await session.list_tools()
                print("\nAvailable Tools:")
                for tool in tools_result.tools:
                    print(f"- {tool.name}: {tool.description}")
                    
                # Example: Call a tool (commented out as it requires actual execution)
                # result = await session.call_tool("list_tables", arguments={})
                # print(f"\nResult of list_tables: {result}")
                
    except Exception as e:
        print(f"\nError connecting to MCP server: {e}")
        print("Please ensure 'npx' is available and the package name is correct.")
        print("If you have the repo cloned locally, update the command to point to the built index.js.")

if __name__ == "__main__":
    asyncio.run(run_mcp_demo())
