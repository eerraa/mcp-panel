"""Files shared by the source installation and the Windows release."""
RESOURCES = (
    "LICENSE", "NOTICE", "profile.example.json",
    "README.md", "README.ko.md", "panel-example.png", "panel-example.ko.png",
    *(f"docs/{guide}{suffix}.md"
      for guide in ("start", "usage", "configuration", "troubleshooting",
                    "agents", "tokens", "development")
      for suffix in ("", ".ko")),
)
