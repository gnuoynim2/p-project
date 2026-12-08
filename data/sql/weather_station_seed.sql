--
-- PostgreSQL database dump
--

\restrict Rm3YYEnIdPPlwstKMJE4CoWuTBnEhdnqqJCmrAZCA6aCpqVgLsmGisblqKhCUnq

-- Dumped from database version 16.16 (Debian 16.16-1.pgdg13+1)
-- Dumped by pg_dump version 16.16 (Debian 16.16-1.pgdg13+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Data for Name: weather_station; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.weather_station (id, name, sido) VALUES (100, '대관령', '강원특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (101, '춘천', '강원특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (105, '강릉', '강원특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (108, '서울', '서울특별시');
INSERT INTO public.weather_station (id, name, sido) VALUES (114, '원주', '강원특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (119, '수원', '경기도');
INSERT INTO public.weather_station (id, name, sido) VALUES (129, '서산', '충청남도');
INSERT INTO public.weather_station (id, name, sido) VALUES (131, '청주', '충청북도');
INSERT INTO public.weather_station (id, name, sido) VALUES (136, '안동', '경상북도');
INSERT INTO public.weather_station (id, name, sido) VALUES (143, '대구', '대구광역시');
INSERT INTO public.weather_station (id, name, sido) VALUES (146, '전주', '전북특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (155, '창원', '경상남도');
INSERT INTO public.weather_station (id, name, sido) VALUES (156, '광주', '전남광주통합특별시');
INSERT INTO public.weather_station (id, name, sido) VALUES (165, '목포', '전남광주통합특별시');
INSERT INTO public.weather_station (id, name, sido) VALUES (174, '순천', '전남광주통합특별시');
INSERT INTO public.weather_station (id, name, sido) VALUES (184, '제주', '제주특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (188, '성산', '제주특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (189, '서귀포', '제주특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (192, '진주', '경상남도');
INSERT INTO public.weather_station (id, name, sido) VALUES (203, '이천', '경기도');
INSERT INTO public.weather_station (id, name, sido) VALUES (216, '태백', '강원특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (221, '제천', '충청북도');
INSERT INTO public.weather_station (id, name, sido) VALUES (232, '천안', '충청남도');
INSERT INTO public.weather_station (id, name, sido) VALUES (236, '부여', '충청남도');
INSERT INTO public.weather_station (id, name, sido) VALUES (245, '정읍', '전북특별자치도');
INSERT INTO public.weather_station (id, name, sido) VALUES (261, '해남', '전남광주통합특별시');
INSERT INTO public.weather_station (id, name, sido) VALUES (262, '고흥', '전남광주통합특별시');
INSERT INTO public.weather_station (id, name, sido) VALUES (278, '의성', '경상북도');
INSERT INTO public.weather_station (id, name, sido) VALUES (281, '영천', '경상북도');
INSERT INTO public.weather_station (id, name, sido) VALUES (288, '밀양', '경상남도');


--
-- PostgreSQL database dump complete
--

\unrestrict Rm3YYEnIdPPlwstKMJE4CoWuTBnEhdnqqJCmrAZCA6aCpqVgLsmGisblqKhCUnq

