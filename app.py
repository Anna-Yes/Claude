import streamlit as st

st.set_page_config(page_title="Hello World", page_icon="👋")

st.title("Hello World")
st.write("Welcome to your minimalistic Streamlit app!")

if st.button("Click me!"):
    st.success("Button clicked! 🎉")
