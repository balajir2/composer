"use client";

import { createContext, useContext } from "react";

type DocsSearchApi = { open: () => void };

export const DocsSearchContext = createContext<DocsSearchApi>({ open() {} });

/** Lets any button under `/docs` open the search dialog. Outside the provider it does nothing. */
export const useDocsSearch = () => useContext(DocsSearchContext);
