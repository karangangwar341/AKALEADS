import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "AKA Growth Engine",
    short_name: "AKA Growth",
    description:
      "AI-powered business development and healthcare prospect intelligence platform for AKA Innovations",
    start_url: "/overview",
    display: "standalone",
    background_color: "#040533",
    theme_color: "#040533",
    icons: [
      {
        src: "/icon-192.png",
        sizes: "192x192",
        type: "image/png",
      },
      {
        src: "/icon-512.png",
        sizes: "512x512",
        type: "image/png",
      },
      {
        src: "/logo.svg",
        sizes: "any",
        type: "image/svg+xml",
      },
    ],
  };
}
