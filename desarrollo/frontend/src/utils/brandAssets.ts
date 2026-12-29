export type Establecimiento = "los-peques" | "el-nuevo-milenio" | "personal";

export const logoLigaMx = "/logos/negocios/logo-liga-mx.png";

export const negocios = {
  "los-peques": {
    nombre: "Los Peques",
    logo: "/logos/negocios/los-peques.png",
    banners: [
      "/logos/negocios/liga-mx-los-peques-01.png",
      "/logos/negocios/liga-mx-los-peques-02.png",
    ],
  },
  "el-nuevo-milenio": {
    nombre: "El Nuevo Milenio",
    logo: "/logos/negocios/el-nuevo-milenio.png",
    banners: [
      "/logos/negocios/liga-mx-el-nuevo-milenio-01.png",
      "/logos/negocios/liga-mx-el-nuevo-milenio-02.png",
    ],
  },
  personal: {
    nombre: "Personal",
    logo: "/logos/negocios/admin.png",
    banners: [],
  },
} as const;

export function applyEstablecimiento(establecimiento: Establecimiento) {
  document.documentElement.dataset.establecimiento = establecimiento;
}
