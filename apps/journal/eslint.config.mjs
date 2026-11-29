import next from "eslint-config-next";

const config = [{ ignores: [".next/**", "next-env.d.ts", "screenshots/**"] }, ...next];

export default config;
